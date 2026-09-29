"""Script tools service: ``bsc.dat`` battle scripts (named disassembly + a stepper on the
reference VM ``ffd.bsc.vm``) and the Android field event scripts (per-map packet listing with
semantic links, plus a corpus-wide usage index: which events give item X, start effect b/e,
open a shop, start formation F…).  Headless; the Script Tools view is a thin layer over it."""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .assets import AssetSource, FileMap
from .tables import DataContext

KIND_TO_TABLE = {'ability': 'commands', 'magic': 'magic', 'item': 'items', 'monster': 'monsters'}


# ================================================================ battle scripts
@dataclass
class BscLine:
    pc: int
    raw: str
    text: str
    label: str = ''
    target: Optional[int] = None


class BscService:
    def __init__(self, assets: AssetSource, ctx: DataContext):
        from ..bsc.container import parse_bsc
        raw = assets.get('bsc.dat')
        if raw is None:
            raise FileNotFoundError('bsc.dat not found')
        self.bsc = parse_bsc(raw)
        self.ctx = ctx
        self._battle_msgs = None

    def namer(self, kind: str, i: int) -> Optional[str]:
        if i is None or i < 0:
            return None
        if kind == 'msg':
            if self._battle_msgs is None:
                self._battle_msgs = self.ctx.sysmsg().get('BattleMessage') or []
            m = self._battle_msgs
            return (m[i].get('en') or '').replace('\n', ' / ') if i < len(m) else None
        t = KIND_TO_TABLE.get(kind)
        if t is None or not self.ctx.available():
            return None
        try:
            r = self.ctx.row(t, i)
        except Exception:
            return None
        return r.name if r else None

    def scripts(self, bank: int) -> List[Tuple[int, str, bool]]:
        """[(id, label, empty)] for a bank; bank 0 = monster AI (id = monster id), bank 1 =
        ability / spell scripts (labelled with the spells / commands that call them)."""
        n = len(self.bsc.records.get(bank, []))
        links = {}
        if bank == 1 and self.ctx.available():
            from ..bsc.census import action_links
            ml, cl = action_links(self.ctx._raw_records('magic'), self.ctx._raw_records('commands'))
            for sid, lst in ml.items():
                links.setdefault(sid, []).extend(f'magic {i} {self.namer("magic", i) or nm}' for i, nm in lst)
            for sid, lst in cl.items():
                links.setdefault(sid, []).extend(f'cmd {i} {self.namer("ability", i) or nm}' for i, nm in lst)
        out = []
        for i in range(n):
            empty = self.bsc.is_empty_slot(bank, i)
            if bank == 0:
                label = self.namer('monster', i) or ''
            else:
                label = '; '.join(links.get(i, [])[:3])
            out.append((i, label, empty))
        return out

    def listing(self, bank: int, sid: int) -> Tuple[Optional[object], List[BscLine]]:
        from ..bsc.disasm import disassemble_script, render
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

    def stepper(self, bank: int, sid: int, mode: str = 'main', seed: int = 1) -> 'BscStepper':
        return BscStepper(self, bank, sid, mode, seed)


class _Host:
    """Interactive ``BscHost``: flags / values / status fields are editable dicts, random draws
    come from a seeded generator (or a forced value), hit-by / learned answer from sets, and
    every battle-side effect is logged instead of performed."""

    def __init__(self, svc: BscService, seed: int):
        from ..bsc.disasm import render
        self._render = render
        self.svc = svc
        self.flags: Dict[Tuple[int, int], bool] = {}
        self.values: Dict[Tuple[int, int], int] = {}
        self.status: Dict[int, int] = {}
        self.hit: set = set()
        self.learned_set: set = set()
        self.actors: Dict[Tuple[int, int], int] = {}      # (kind, id) -> actor index
        self.rng = random.Random(seed)
        self.forced_rand: Optional[int] = None
        self.log: List[str] = []

    def get_flag(self, fr, bank, key):
        return self.flags.get((bank, key), False)

    def set_flag(self, fr, bank, key, value):
        self.flags[(bank, key)] = bool(value)
        self.log.append(f'flag[{bank}][{key}] = {int(bool(value))}')

    def get_value(self, fr, bank, key):
        if bank == 0:
            return key
        return self.values.get((bank, key), 0)

    def set_value(self, fr, bank, key, value):
        self.values[(bank, key)] = value
        self.log.append(f'value[{bank}][{key}] = {value}')

    def get_status(self, fr, fld):
        return self.status.get(fld, 0)

    def clear_status(self, fr, fld, mask):
        self.status[fld] = self.status.get(fld, 0) & ~mask

    def search(self, fr, kind, ident):
        return self.actors.get((kind, ident))

    def actor_active(self, index):
        return True

    def var(self, key):
        return self.values.get((3, key), 0)

    def rand(self, n):
        v = self.forced_rand if self.forced_rand is not None else self.rng.randrange(max(1, n))
        self.log.append(f'rand({n}) -> {v}')
        return v % max(1, n)

    def hit_by(self, fr, kind, ident):
        return (kind, ident) in self.hit

    def learned(self, fr, kind, ident):
        return (kind, ident) in self.learned_set

    def set_action(self, fr, type_, ident):
        kind = {0: 'ability', 1: 'magic', 2: 'item'}.get(type_)
        nm = self.svc.namer(kind, ident) if kind else None
        self.log.append(f'ACTION {kind or type_} {ident}' + (f' <{nm}>' if nm else ''))
        return True

    def effect(self, fr, ins):
        self.log.append(f'effect {self._render(ins, self.svc.namer)}')
        return None


class BscStepper:
    """One script on the reference VM.  ``step()`` = one ``BattleScriptExec`` call (runs until
    the script yields, queues an action, returns or ends); ``trace`` lists the PCs it executed."""

    MODES = {'init': 0, 'counter': 1, 'confused': 2, 'death': 3, 'main': 100}

    def __init__(self, svc: BscService, bank: int, sid: int, mode: str, seed: int):
        from ..bsc.vm import BscVM, Frame
        self.svc, self.bank, self.sid, self.mode = svc, bank, sid, mode
        self.host = _Host(svc, seed)
        self.vm = BscVM(svc.bsc.data, self.host)
        rec = svc.bsc.record(bank, sid)
        m = self.MODES[mode]
        entry = rec.entry(m) if rec else None
        self.ok = entry is not None
        if self.ok:
            self.vm.push(Frame(bank=bank, mode=m, pc=entry))
        self.calls = 0
        self.last_trace: List[int] = []

    @property
    def pc(self) -> Optional[int]:
        if self.vm.top < 0:
            return None
        return self.vm.frames[self.vm.top].pc

    @property
    def finished(self) -> bool:
        return self.vm.top < 0 or self.pc == 0

    def step(self) -> int:
        n0 = len(self.vm.trace)
        self.host.log.append(f'--- BattleScriptExec #{self.calls + 1}')
        try:
            r = self.vm.exec()
        except RuntimeError as e:
            self.host.log.append(f'!! {e}')
            r = 0
        self.calls += 1
        self.last_trace = [i.pc for i in self.vm.trace[n0:]]
        self.host.log.append(f'returned {r}' + ('' if not self.finished else ' (script finished)'))
        return r


# ================================================================ field events
SEMANTIC = {
    0x08: ('items', lambda a: _w(a, 1)),              # AddItem  B W B
    0x0d: ('abilities', lambda a: _w(a, 2)),          # LearnForgetAbility  B B W B
    0x0e: ('magic', lambda a: _w(a, 2)),              # LearnForgetMagic    B B W B
}

SINGULAR = {'items': 'item', 'magic': 'magic', 'abilities': 'ability'}


def _w(a: bytes, p: int) -> Optional[int]:
    return (a[p] << 8) | a[p + 1] if len(a) >= p + 2 else None


@dataclass
class EventPacket:
    index: int
    op: int
    raw: bytes
    text: str
    links: list = field(default_factory=list)       # (label, kind, key)


class EventService:
    def __init__(self, assets: AssetSource, ctx: DataContext):
        self.assets, self.ctx = assets, ctx
        self._maps = None
        self._index = None

    def maps(self) -> List[Tuple[int, int, int]]:
        """[(group, pack, map id)] of every Android map with an event pack."""
        if self._maps is None:
            from ..android_export.ffsmith_bake import iter_android_maps
            self._maps = {}
            for g, p, m, raw in iter_android_maps(FileMap(self.assets)):
                self._maps[(g, m)] = (p, raw)
        return sorted((g, p, m) for (g, m), (p, _r) in self._maps.items())

    def events(self, group: int, map_id: int) -> dict:
        from ..events.android import parse_android_event_pack
        self.maps()
        return parse_android_event_pack(self._maps[(group, map_id)][1])

    def packets(self, script: list) -> List[EventPacket]:
        from ..events.opcodes import disassemble_script_block
        out = []
        for i, s in enumerate(script):
            s = bytes(s or b'')
            if not s:
                out.append(EventPacket(i, -1, b'', '(empty)'))
                continue
            out.append(EventPacket(i, s[0], s, disassemble_script_block(s, version='android').strip(),
                                   self.links(s)))
        return out

    def links(self, s: bytes) -> list:
        op, a = s[0], s[1:]
        out = []

        def name(t, i):
            if not self.ctx.available():
                return ''
            try:
                r = self.ctx.row(t, i)
            except Exception:
                return ''
            return r.name if r else ''
        if op in SEMANTIC:
            t, f = SEMANTIC[op]
            i = f(a)
            if i:
                out.append((f'{SINGULAR[t]} {i} {name(t, i)}'.strip(), t, i))
        elif op == 0x25 and len(a) >= 2:
            out.append((f'effect {a[0]}/{a[1]}', 'effect', (a[0], a[1])))
        elif op == 0x4f and len(a) >= 9:
            from ..shops.parser import parse_shop_block
            sh = parse_shop_block(s)
            t = 'magic' if sh.is_magic else 'items'
            for i in sh.ids:
                out.append((f'sells {i} {name(t, i)}'.strip(), t, i))
        elif op == 0x50 and len(a) >= 3 and a[0] == 0:
            out.append((f'formation {_w(a, 1)}', 'formation', _w(a, 1)))
        return out

    def usage_index(self) -> Dict[tuple, List[tuple]]:
        """{(kind, key): [(group, map, event, script, packet)]} over every map — built once."""
        if self._index is None:
            from ..events.android import parse_android_event_pack
            idx = defaultdict(list)
            self.maps()
            for (g, m), (_p, raw) in self._maps.items():
                res = parse_android_event_pack(raw)
                for ei, ev in enumerate(res.get('events') or []):
                    for si, s in enumerate(ev['scripts']):
                        s = bytes(s or b'')
                        if not s:
                            continue
                        idx[('op', s[0])].append((g, m, ei, si))
                        for _lab, kind, key in self.links(s):
                            idx[(kind, key)].append((g, m, ei, si))
            self._index = dict(idx)
        return self._index
