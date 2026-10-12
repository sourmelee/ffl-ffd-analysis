#!/usr/bin/env python3
"""job_progression.py — dump / validate FFD's job learn tables and ability data.

Reads the user's own Android ``boot_data.dat`` (and optionally
``system_message.msd`` for names).  Nothing is written unless ``--json``.

    python tools/job_progression.py --boot boot_data.dat [--msd system_message.msd]
    python tools/job_progression.py --boot ... --job 5          # one job
    python tools/job_progression.py --boot ... --abilities      # who teaches what
    python tools/job_progression.py --boot ... --validate       # structural checks (exit 1 on failure)
    python tools/job_progression.py --boot ... --json out.json

Spec: ``docs/formats/job_progression.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.jobs import progression as P  # noqa: E402

KIND = {0: '-', 1: 'ABIL', 2: 'MAGIC', 3: 'SPECIAL'}


class Names:
    def __init__(self, msd: bytes | None, lang: str = 'en'):
        self.t = {}
        if msd:
            from ffd.text.system_message import parse_system_message_msd
            self.t = parse_system_message_msd(msd)
        self.lang = lang

    def get(self, kind: str, i: int, fallback: str = '') -> str:
        recs = self.t.get(kind, [])
        if 0 <= i < len(recs):
            return recs[i].get(self.lang, '') or fallback
        return fallback


def load(boot: bytes):
    from ffd.abilities.parser import parse_magic_android
    jobs = P.parse_job_records(boot)
    defs = P.parse_ability_defs(boot)
    cmds = P.parse_command_defs(boot)
    magic = [(r['body'][0], r['body'][1]) for r in parse_magic_android(boot)]
    return jobs, defs, cmds, magic


def entry_name(e: P.LearnEntry, defs, names: Names) -> str:
    if e.kind == P.LEARN_ABILITY:
        n = names.get('PassiveAbility', e.ident, defs[e.ident].name if e.ident < len(defs) else '?')
        return f'ability {e.ident} {n}'
    if e.kind == P.LEARN_MAGIC:
        return f'magic {e.ident} {names.get("Magic", e.ident)}'
    if e.kind == P.LEARN_SPECIAL:
        return f'special {e.ident}' + (' (+1 ability slot)' if e.ident == P.SPECIAL_SLOT else '')
    return '-'


def dump_job(j: P.JobRecord, defs, cmds, names: Names) -> str:
    out = [f'job {j.id:2d} {names.get("Job", j.id, j.name)}  side={j.side_mask} '
           f'flags=0x{j.flags:02x} (ap={int(j.ap_enabled)}) menu_order={j.menu_order} '
           f'base_slots={j.base_slots} equip_class={j.equip_class} '
           f'equip_types=0x{j.equip_type_mask:08x} growth={list(j.growth)}']
    inn = [f'{a}:{names.get("PassiveAbility", a, defs[a].name)}' for a in j.innate if a]
    out.append(f'   innate: {", ".join(inn) or "-"}')
    if any(e.threshold or e.kind for e in j.learn):
        cum = j.cumulative_ap()
        for k, e in enumerate(j.learn):
            out.append(f'   Lv{k + 1:2d}  AP {e.threshold:4d} (total {cum[k]:5d})  {entry_name(e, defs, names)}')
        m = P.MemberProgress(job=j.id)
        m.job_levels[j.id] = 20
        out.append(f'   slots at master: {P.slot_capacity(j, m)} (gains at Lv{j.slot_levels()})')
    return '\n'.join(out)


def ability_sources(jobs, defs):
    src = {}
    for j in jobs:
        for k, e in enumerate(j.learn):
            if e.kind == P.LEARN_ABILITY:
                src.setdefault(e.ident, []).append((j.id, k + 1))
    innate = {}
    for j in jobs:
        for a in j.innate:
            if a:
                innate.setdefault(a, []).append(j.id)
    return src, innate


def json_data(jobs, names: Names) -> dict:
    """The ``--json`` export: every job's header fields and its 20 learn entries."""
    return {'jobs': [{'id': j.id, 'name': names.get('Job', j.id, j.name), 'side': j.side_mask,
                      'flags': j.flags, 'menu_order': j.menu_order, 'base_slots': j.base_slots,
                      'innate': [x for x in j.innate if x],
                      'learn': [[e.threshold, e.kind, e.ident] for e in j.learn]} for j in jobs]}


def validate(jobs, defs, cmds, magic):
    """Structural invariants of the retail tables. Returns list of (check, ok, detail)."""
    res = []
    ap_jobs = [j for j in jobs if j.ap_enabled]
    res.append(('33 job records', len(jobs) == 33, len(jobs)))
    res.append(('AP jobs are exactly ids 2..18', [j.id for j in ap_jobs] == list(range(2, 19)),
                [j.id for j in ap_jobs]))
    res.append(('non-AP jobs have empty learn tables',
                all(not any(e.threshold or e.kind or e.ident for e in j.learn)
                    for j in jobs if not j.ap_enabled), ''))
    bad = [(j.id, k) for j in ap_jobs for k, e in enumerate(j.learn) if e.threshold <= 0]
    res.append(('every AP-job threshold > 0 (IsMemberAddApEnable never blocks early)', not bad, bad))
    kinds = {e.kind for j in jobs for e in j.learn}
    res.append(('learn kinds ⊆ {0,1,2,3}', kinds <= {0, 1, 2, 3}, sorted(kinds)))
    bad = [(j.id, e.ident) for j in jobs for e in j.learn
           if e.kind == 1 and not (0 < e.ident < min(len(defs), 128))]
    res.append(('ability ids in 1..112 (and < 128, so they are recorded)', not bad, bad))
    bad = [(j.id, e.ident) for j in jobs for e in j.learn
           if e.kind == 2 and not (0 < e.ident < 256)]
    res.append(('magic ids in 1..255 (the learnable half of the 512-entry table)', not bad, bad))
    bad = [(j.id, e.ident) for j in jobs for e in j.learn if e.kind == 3 and e.ident != 1]
    res.append(('every special entry is id 1 (+1 slot)', not bad, bad))
    slots = {j.id: j.slot_levels() for j in ap_jobs}
    res.append(('slot gains at Lv10 and Lv19 on every AP job but Memorist(13)',
                all(v == [10, 19] for k, v in slots.items() if k != 13) and slots.get(13) == [],
                slots))
    res.append(('Lv20 entry of every AP job is not empty',
                all(j.learn[19].kind != 0 for j in ap_jobs), ''))
    bad = [(j.id, a) for j in jobs for a in j.innate if a and not a < len(defs)]
    res.append(('innate ids inside the ability table', not bad, bad))
    src, _ = ability_sources(jobs, defs)
    dup = {a: v for a, v in src.items() if len(v) > 1}
    res.append(('no ability is taught by two jobs', not dup, dup))
    cmd_ab = [d for d in defs if d.command]
    res.append(('every command-granting ability points inside the command table',
                all(d.command < len(cmds) for d in cmd_ab), ''))
    known_cats = {c for c, _ in magic}
    res.append(('magic categories < 20 (m+0x28c has 20 level words)', max(known_cats) < 20,
                sorted(known_cats)))
    orders = [j.menu_order for j in jobs if j.listed and j.ap_enabled]
    res.append(('menu_order unique among AP jobs', len(orders) == len(set(orders)), orders))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--boot', required=True)
    ap.add_argument('--msd', help='system_message.msd for localized names')
    ap.add_argument('--lang', default='en')
    ap.add_argument('--job', type=int)
    ap.add_argument('--abilities', action='store_true')
    ap.add_argument('--validate', action='store_true')
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    with open(a.boot, 'rb') as fh:
        boot = fh.read()
    names = Names(open(a.msd, 'rb').read() if a.msd else None, a.lang)
    jobs, defs, cmds, magic = load(boot)
    if a.validate:
        bad = 0
        for name, ok, detail in validate(jobs, defs, cmds, magic):
            print(f'{"PASS" if ok else "FAIL"}  {name}' + ('' if ok else f'  {detail}'))
            bad += not ok
        return 1 if bad else 0
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(json_data(jobs, names), fh, ensure_ascii=False, indent=1)
        print(f'wrote {a.json}')
        return 0
    if a.abilities:
        src, innate = ability_sources(jobs, defs)
        for d in defs:
            cmd = f' → command {d.command} {names.get("CommandAbility", d.command)}' if d.command else ''
            where = ', '.join(f'{names.get("Job", j)} Lv{lv}' for j, lv in src.get(d.id, []))
            inn = ', '.join(names.get('Job', j) for j in innate.get(d.id, []))
            print(f'{d.id:3d} {names.get("PassiveAbility", d.id, d.name):22s} cost {d.cost} '
                  f'cat {d.category:2d}/{d.priority} rank 0x{d.rank & 0xffff:04x} '
                  f'f130 0x{d.flags130:02x}{cmd}' + (f' | learn: {where}' if where else '')
                  + (f' | innate: {inn}' if inn else ''))
        return 0
    for j in jobs:
        if a.job is None or j.id == a.job:
            print(dump_job(j, defs, cmds, names))
    return 0


if __name__ == '__main__':
    sys.exit(main())
