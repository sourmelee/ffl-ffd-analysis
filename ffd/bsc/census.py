"""Corpus census of battle-script instructions — who uses an opcode, and how.

Walks every distinct record of the user's own ``bsc.dat`` (reachable code only,
``iter_reachable``) and attributes each site to its owners:

* bank 0, script id = monster id (0..644; an empty slot aliases the next
  record, so one record can serve several ids) or a formation battle-event
  script (1000..1004, named by the ``form.bin`` formations that use it);
* bank 1, script id = action choreography of a spell (magic body[28..29]) or a
  command ability (body[20..21] − 1).

Nothing is stored: the census is computed from the files at run time.
``tools/bsc_disasm.py --census 0x6e`` prints it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .container import BscFile
from .disasm import iter_reachable


@dataclass
class Site:
    bank: int
    record: int                     # file offset of the record header
    pc: int
    name: str                       # instruction name (e.g. ATK_MAGIC_MND)
    args: dict
    slots: List[int] = field(default_factory=list)       # script ids that run this record
    owners: List[str] = field(default_factory=list)      # human-readable owners


def slot_map(bsc: BscFile, bank: int) -> Dict[int, List[int]]:
    """record offset -> every script id whose slot runs it (empty slots alias)."""
    out = defaultdict(list)
    for sid in range(len(bsc.records.get(bank, []))):
        rec = bsc.record(bank, sid)
        if rec is not None:
            out[rec.offset].append(sid)
    return out


def find_sites(bsc: BscFile, op: int, banks=(0, 1)) -> List[Site]:
    """Every reachable instruction with opcode ``op``."""
    sites = []
    for bank in banks:
        slots = slot_map(bsc, bank)
        for rec in bsc.distinct_records(bank):
            ins = iter_reachable(bsc.data, rec.entries().values(), rec.offset + 8, rec.end)
            for pc in sorted(ins):
                i = ins[pc]
                if i.op == op:
                    sites.append(Site(bank, rec.offset, pc, i.name, dict(i.args), sorted(slots[rec.offset])))
    return sites


def owners(site: Site, *, monster_names: Optional[dict] = None, placed: Optional[set] = None,
           formation_scripts: Optional[dict] = None, magic_links: Optional[dict] = None,
           command_links: Optional[dict] = None) -> List[str]:
    """Describe who runs ``site`` (all lookups optional)."""
    out = []
    for sid in site.slots:
        if site.bank == 0:
            if sid >= 1000:
                forms = (formation_scripts or {}).get(sid, [])
                out.append(f'formation script {sid}' + (f' ({len(forms)} formations)' if forms else ' (unused)'))
            else:
                nm = (monster_names or {}).get(sid, '?')
                tag = '' if placed is None else (' [placed]' if sid in placed else ' [not in form.bin]')
                out.append(f'monster {sid} {nm}{tag}')
        else:
            for kind, links in (('magic', magic_links), ('command', command_links)):
                for ident, nm in (links or {}).get(sid, []):
                    out.append(f'{kind} {ident} {nm}')
    return out


def form_usage(forms: dict):
    """(monster ids placed in any formation, {battle-script id: [(bank, formation id)]})."""
    placed, scripts = set(), defaultdict(list)
    for bank, recs in forms.items():
        for fid, r in recs.items():
            for e in r.get('enemies', []):
                placed.add(e['enemy_id'])
            if r.get('battle_script', 0) > 0:
                scripts[r['battle_script']].append((bank, fid))
    return placed, dict(scripts)


def action_links(magic_records, command_records):
    """bank-1 script id -> [(magic id, name)] / [(command id, name)] from boot_data records."""
    ml, cl = defaultdict(list), defaultdict(list)
    for r in magic_records:
        b = r['body']
        sid = (b[28] << 8) | b[29]
        if sid:
            ml[sid].append((r['id'], r.get('name', '')))
    for r in command_records:
        b = r['body']
        sid = ((b[20] << 8) | b[21]) - 1
        if sid >= 0:
            cl[sid].append((r['id'], r.get('name', '')))
    return dict(ml), dict(cl)


def summarize(sites: List[Site], key=lambda s: s.args.get('sub')) -> Dict:
    """{key: {'records': n distinct, 'sites': n, 'slots': n script ids, 'bank0': .., 'bank1': ..}}."""
    out = {}
    for s in sites:
        k = key(s)
        d = out.setdefault(k, {'sites': 0, 'records': set(), 'slots': set(), 'bank0': set(), 'bank1': set()})
        d['sites'] += 1
        d['records'].add(s.record)
        d['slots'].update((s.bank, x) for x in s.slots)
        d[f'bank{s.bank}'].add(s.record)
    return {k: {'sites': v['sites'], 'records': len(v['records']), 'slots': len(v['slots']),
                'bank0_records': len(v['bank0']), 'bank1_records': len(v['bank1'])}
            for k, v in sorted(out.items(), key=lambda kv: (kv[0] is None, kv[0]))}


ACTION_TYPES = {0: "command", 1: "magic", 2: "item", 3: "none"}


@dataclass
class ActionUse:
    """One action a bank-0 script can choose (ACTION 0x64 or one ACTION_RANDOM 0x65 choice)."""
    record: int                     # file offset of the bank-0 record
    pc: int
    type: int                       # 0 command ability, 1 magic, 2 item, 3 none
    id: int
    target_mode: Optional[int]      # mode of the nearest preceding TARGET (0x0A) in pc order, if any
    weight: Optional[int] = None    # ACTION_RANDOM percentage, None for ACTION
    slots: List[int] = field(default_factory=list)       # monster / formation script ids


def action_census(bsc: BscFile) -> List[ActionUse]:
    """Every action a monster AI or formation script can select, with its TARGET mode.

    The target mode is the mode of the closest TARGET instruction before the action
    in address order within the record (the retail pattern is ``TARGET m; ACTION t id;
    END_ACTION``). Mode 250 (0xFA, last attacker) is a real retail choice: with no
    attacker the original crashes, so a harness must not force it outside a counter.
    """
    out: List[ActionUse] = []
    slots = slot_map(bsc, 0)
    for rec in bsc.distinct_records(0):
        ins = iter_reachable(bsc.data, rec.entries().values(), rec.offset + 8, rec.end)
        mode = None
        for pc in sorted(ins):
            i = ins[pc]
            if i.op == 0x0A:
                mode = i.args.get("mode")
            elif i.op == 0x64:
                out.append(ActionUse(rec.offset, pc, i.args["type"], i.args["id"], mode, None, sorted(slots[rec.offset])))
            elif i.op == 0x65:
                for weight, kind, ident in i.args["choices"]:
                    out.append(ActionUse(rec.offset, pc, kind, ident, mode, weight, sorted(slots[rec.offset])))
    return out


def actions_by_id(uses: List[ActionUse], kind: int = 1) -> Dict[int, List[int]]:
    """action id -> sorted bank-0 script ids that can select it (default: spells)."""
    out: Dict[int, set] = defaultdict(set)
    for u in uses:
        if u.type == kind:
            out[u.id].update(u.slots)
    return {k: sorted(v) for k, v in sorted(out.items())}
