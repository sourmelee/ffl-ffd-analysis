"""Mobile (FFL i-appli) sources for the Workbench views — the platform switch.

The Android build stays the authority (FFSeraph / FFSmith); these classes let the Data
Browser, Script Tools and Battle Sandbox show a Mobile chapter scratchpad side by side:

* :class:`MobileAssets` — one chapter ``.sp`` (the user's own file; nothing is copied);
* :class:`MobileDataContext` — the Data Browser tables from the jar-verified readers
  (:mod:`ffd.mobile.tables`); the v8 record bodies have the Android body layout, so the
  Android field decoders, byte maps and engine-struct views apply unchanged;
* :class:`MobileEventService` / :class:`MobileBscService` — Script Tools over the jar-exact
  map parser (:mod:`ffd.mobile.maps`, :mod:`ffd.mobile.events`) and the Mobile battle-script
  decoder (:mod:`ffd.mobile.bsc`);
* :func:`differential` — the Mobile <-> Android model comparison (:mod:`ffd.mobile.xplat`).
"""
from __future__ import annotations

import os
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from .tables import DataContext, Row

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

#: Mobile record name / description fields per Data Browser table (decompile names)
NAME_FIELDS = {'items': ('field_256', 'field_257'), 'magic': ('field_148', 'field_149'),
               'abilities': ('field_34', 'field_35'), 'commands': ('field_500', 'field_501'),
               'jobs': ('field_241', 'field_242'), 'monsters': ('field_479', None)}


def scratchpad_dir() -> Optional[str]:
    """``$FFL_MOBILE_SP`` or ``<project>/Mobile/Scratchpads`` (local files, never committed)."""
    for d in (os.environ.get('FFL_MOBILE_SP'), os.path.join(PROJECT, 'Mobile', 'Scratchpads')):
        if d and os.path.isdir(d):
            return d
    return None


def scratchpads(directory: Optional[str] = None) -> List[str]:
    d = directory or scratchpad_dir()
    if not d:
        return []
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith('.sp'))


def default_scratchpad() -> Optional[str]:
    sps = scratchpads()
    for p in sps:
        if os.path.basename(p).lower() == 'chapter3.sp':
            return p
    return sps[0] if sps else None


class MobileAssets:
    """The files of one Mobile chapter scratchpad (``ffd.containers.sp.parse_sp``)."""

    def __init__(self, sp_path: Optional[str] = None, files: Optional[Dict[str, bytes]] = None):
        self.path = sp_path
        if files is None:
            if not sp_path or not os.path.isfile(sp_path):
                files = {}
            else:
                from ..containers.sp import parse_sp
                files = parse_sp(sp_path)
        self.files = files
        self.data, self.raw_dir = None, None         # AssetSource compatibility

    def get(self, name: str) -> Optional[bytes]:
        return self.files.get(name)

    def has(self, name: str) -> bool:
        return name in self.files

    def describe(self) -> str:
        return f'mobile {os.path.basename(self.path)}' if self.path else 'mobile (no scratchpad)'


class MobileDataContext(DataContext):
    """Data Browser tables of a Mobile chapter (``platform = 'mobile'``)."""

    platform = 'mobile'

    def __init__(self, assets: MobileAssets):
        super().__init__(assets)
        self._tables = None

    def tables(self) -> dict:
        if self._tables is None:
            from ..mobile.tables import parse_all
            self._tables = parse_all(self.boot)
        return self._tables

    def sysmsg(self) -> dict:
        return {}                                  # Mobile names are the boot (Japanese) names

    def _raw_records(self, key):
        if key not in NAME_FIELDS:
            raise KeyError(key)
        nf, df = NAME_FIELDS[key]
        out = []
        for i, r in enumerate(self.tables()[key]):
            if r is None:
                continue
            out.append({'id': i, 'name': r.get(nf, ''), 'desc': r.get(df, '') if df else '',
                        'body': r.get('_body', b'')})
        return out

    def _fusions(self) -> List[Row]:
        raise FileNotFoundError('Mobile has no fusion table (boot §7 is the level table)')

    def _shops(self) -> List[Row]:
        from ..mobile.maps import all_maps
        from ..mobile.shops import parse_shop
        seen: Dict[tuple, list] = defaultdict(list)
        for mid, m in all_maps(self.assets.files).items():
            for ni, npc in enumerate(m['npcs']):
                for ci, c in enumerate(npc['commands']):
                    if c and c[0] == 0x4f:
                        s = parse_shop(c)
                        seen[(s['type'], s['title'], tuple(s['ids'][:s['count']]))].append((mid, ni, ci))
        rows = []
        for i, ((typ, title, ids), sites) in enumerate(sorted(seen.items(), key=lambda kv: kv[1][0])):
            kind = 'items' if typ == 0 else 'magic'
            f = {'kind': kind, 'title': title, 'count': len(ids), 'ids': list(ids),
                 'sites': ' '.join(f'm{m}/npc{n}/c{c}' for m, n, c in sites)}
            rows.append(Row(i, f'{kind} shop @ map {sites[0][0]}', fields=f))
        return rows

    def mobile_ap(self, job_id: int, ap: int, cap: int = 20) -> dict:
        """AP calculator on the Mobile job table — :func:`ffd.mobile.progression.add_ap`'s
        level loop from job level 0 (jar-verified rule)."""
        jr = self.tables()['jobs'][job_id]
        thr, kinds, ids = jr['field_251'], jr['field_252'], jr['field_253']
        enabled = bool(jr['field_255'] & 1)
        lv, carried, learned = 0, 0, []
        if enabled and thr[0] > 0:
            carried = ((ap + 0x8000) & 0xFFFF) - 0x8000          # s16, as the member stores it
            while True:
                if lv >= 20 or lv >= cap:
                    carried = 0
                    break
                if thr[lv] > carried:
                    break
                if kinds[lv] in (1, 2, 3):
                    learned.append((kinds[lv], ids[lv]))
                carried -= thr[lv]
                lv += 1
        cum, t = [], 0
        for k in range(20):
            if thr[k] <= 0:
                break
            t += thr[k]
            cum.append(t)
        nxt = thr[lv] if lv < 20 and thr[lv] > 0 else None
        return {'job': job_id, 'level': lv, 'ap_carried': carried, 'next_threshold': nxt,
                'to_next': (nxt - carried) if nxt else None, 'learned': learned,
                'cumulative': cum, 'ap_enabled': enabled}


# ------------------------------------------------------------- Script Tools
class MobileEventService:
    """``EventService`` interface over a Mobile chapter: group = 0, pack = mpk number."""

    platform = 'mobile'

    def __init__(self, assets: MobileAssets, ctx: Optional[DataContext] = None):
        self.assets, self.ctx = assets, ctx
        self._maps = None
        self._index = None

    def _all(self):
        if self._maps is None:
            from ..mobile.maps import all_maps
            from ..mobile.tables import parse_pack_directory
            boot = self.assets.get('boot_data.dat')
            self._dir = parse_pack_directory(boot) if boot else {}
            self._maps = all_maps(self.assets.files) if boot else {}
        return self._maps

    def maps(self) -> List[Tuple[int, int, int]]:
        m = self._all()
        return [(0, self._dir[mid][0], mid) for mid in sorted(m)]

    def events(self, group: int, map_id: int) -> dict:
        m = self._all()[map_id]
        evs = []
        for npc in m['npcs']:
            rec = npc['record']
            evs.append({'event_id': int.from_bytes(rec[0:2], 'big'), 'type': rec[7], 'boot': 0,
                        'chara_img': rec[4], 'chara_var': rec[5], 'scripts': npc['commands'], 'record': rec})
        return {'events': evs, 'name': m['name'], 'areas': m['triggers']}

    def packets(self, script: list):
        from ..mobile.events import describe
        from .scripts import EventPacket
        out = []
        for i, s in enumerate(script):
            s = bytes(s or b'')
            if not s:
                out.append(EventPacket(i, -1, b'', '(empty)'))
                continue
            d = describe(s[0])
            out.append(EventPacket(i, s[0], s, f"{d['name']:<22s} {s[1:].hex(' ')}", self.links(s)))
        return out

    def links(self, s: bytes) -> list:
        op, out = s[0], []

        def name(t, i):
            if self.ctx is None or not self.ctx.available():
                return ''
            try:
                r = self.ctx.row(t, i)
            except Exception:
                return ''
            return r.name if r else ''

        def w(p):
            return int.from_bytes(s[p:p + 2], 'big', signed=True) if len(s) >= p + 2 else None
        if op == 0x08 and len(s) >= 4:
            i = w(2)
            out.append((f'item {i} {name("items", i)}'.strip(), 'items', i))
        elif op == 0x0d and len(s) >= 3:
            out.append((f'ability {s[2]} {name("abilities", s[2])}'.strip(), 'abilities', s[2]))
        elif op == 0x0e and len(s) >= 4:
            i = w(2)
            out.append((f'magic {i} {name("magic", i)}'.strip(), 'magic', i))
        elif op == 0x4f and len(s) >= 10:
            from ..mobile.shops import parse_shop
            sh = parse_shop(s)
            t = 'items' if sh['type'] == 0 else 'magic'
            for i in sh['ids'][:sh['count']]:
                out.append((f'sells {i} {name(t, i)}'.strip(), t, i))
        return out

    def usage_index(self) -> Dict[tuple, List[tuple]]:
        if self._index is None:
            idx = defaultdict(list)
            for mid, m in self._all().items():
                for ei, npc in enumerate(m['npcs']):
                    for si, s in enumerate(npc['commands']):
                        if not s:
                            continue
                        idx[('op', s[0])].append((0, mid, ei, si))
                        for _lab, kind, key in self.links(s):
                            idx[(kind, key)].append((0, mid, ei, si))
            self._index = dict(idx)
        return self._index


class MobileBscService:
    """``BscService`` listing interface over a Mobile ``bsc.dat`` (Mobile decoder; no stepper:
    the reference VM ``ffd.bsc.vm`` is the Android one)."""

    platform = 'mobile'

    def __init__(self, assets: MobileAssets, ctx: Optional[DataContext] = None):
        from ..mobile.bsc import parse
        raw = assets.get('bsc.dat')
        if raw is None:
            raise FileNotFoundError('bsc.dat not in this scratchpad')
        self.bsc = parse(raw)
        self.ctx = ctx

    def namer(self, kind: str, i: int) -> Optional[str]:
        t = {'ability': 'commands', 'magic': 'magic', 'item': 'items', 'monster': 'monsters'}.get(kind)
        if t is None or self.ctx is None or i is None or i < 0:
            return None
        try:
            r = self.ctx.row(t, i)
        except Exception:
            return None
        return r.name if r else None

    def scripts(self, bank: int):
        n = len(self.bsc.records.get(bank, []))
        return [(i, (self.namer('monster', i) or '') if bank == 0 else '', self.bsc.is_empty_slot(bank, i))
                for i in range(n)]

    def listing(self, bank: int, sid: int):
        from ..bsc.disasm import render
        from ..mobile.bsc import disassemble_script
        from .scripts import BscLine
        rec, entries, ins = disassemble_script(self.bsc, bank, sid)
        if rec is None:
            return None, []
        labels = {pc: name for name, pc in entries.items()}
        targets = {i.target for i in ins.values() if i.target is not None}
        out = []
        for pc in sorted(ins):
            i = ins[pc]
            lab = labels.get(pc) or (f'L_{pc:x}' if pc in targets else '')
            out.append(BscLine(pc, i.raw.hex(), render(i, self.namer), lab, i.target))
        return rec, out

    def stepper(self, *a, **k):
        raise NotImplementedError('the battle-script stepper runs the Android VM; Mobile listings only')


# ---------------------------------------------------------- Battle Sandbox
def differential(kind: str, n: int = 200, seed: int = 20261005, sp_path: Optional[str] = None,
                 tables: Optional[dict] = None) -> dict:
    """Mobile model vs Android model on ``n`` random inputs (:func:`ffd.mobile.xplat.differential`)."""
    from ..mobile.tables import parse_all
    from ..mobile.xplat import differential as run
    if tables is None:
        a = MobileAssets(sp_path or default_scratchpad())
        boot = a.get('boot_data.dat')
        if boot is None:
            raise FileNotFoundError('no Mobile scratchpad (set $FFL_MOBILE_SP or choose a .sp)')
        tables = parse_all(boot)
    return run(tables, kind, n, seed)
