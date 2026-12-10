#!/usr/bin/env python3
"""bsc_disasm.py — disassemble / validate Android FFD battle scripts (``bsc.dat``).

Examples::

    python tools/bsc_disasm.py --id 1                  # Goblin's AI (bank 0 = monster id)
    python tools/bsc_disasm.py --bank 0 --id 1000      # prologue formation event script
    python tools/bsc_disasm.py --monster "Magic Pot"   # look a monster up by English name
    python tools/bsc_disasm.py --all > bsc_all.txt     # every distinct record
    python tools/bsc_disasm.py --validate              # corpus invariants (exit 1 on failure)
    python tools/bsc_disasm.py --id 48 --json          # machine-readable
    python tools/bsc_disasm.py --census 0x6e --form form.bin   # who uses ATTACK, per sub-op
    python tools/bsc_disasm.py --actions > actions.json       # every action monster AI can choose (ids only)

Names (monsters/abilities/magic/items/characters) come from
``system_message.msd`` when found (``--msd``); the listing works without it.
Spec: ``docs/formats/battle_scripts.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
sys.path.insert(0, PY_ROOT)

from ffd.bsc import parse_bsc, format_script, disassemble_script, iter_reachable  # noqa: E402
from ffd.bsc.opcodes import OPCODES  # noqa: E402

PROJECT = os.path.dirname(PY_ROOT)
DEFAULT_BSC = [os.path.join(PROJECT, 'Android', d, 'bsc.dat') for d in ('raw_obb', 'proper_obb')]
DEFAULT_MSD = [os.path.join(PROJECT, 'Android', d, 'system_message.msd')
               for d in ('proper_obb', 'proper_obb_new')]
DEFAULT_BOOT = [os.path.join(PROJECT, 'Android', d, 'boot_data.dat') for d in ('raw_obb', 'proper_obb')]

KIND_TO_ASSET = {'ability': 'CommandAbility', 'magic': 'Magic', 'item': 'Item',
                 'chara': 'Character', 'monster': 'Monster', 'msg': 'BattleMessage'}


def _first(paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


def make_namer(msd_path):
    if not msd_path:
        return None, None
    from ffd.text.system_message import SystemMessageLookup
    with open(msd_path, 'rb') as f:
        lk = SystemMessageLookup(f.read())

    def namer(kind, i):
        asset = KIND_TO_ASSET.get(kind)
        if asset is None or i < 0:
            return None
        try:
            s = lk.name(asset, i) or None
        except Exception:
            return None
        return s.replace('\n', ' / ') if s else s
    return namer, lk


def validate(bsc, boot=None):
    """Corpus invariants. Returns list of (check, ok, detail)."""
    D = bsc.data
    out = []
    n_rec = sum(len(bsc.distinct_records(b)) for b in bsc.records)
    out.append(('banks', len(bsc.records) == 2, f'{len(bsc.records)} banks'))
    out.append(('slots per bank', all(len(v) == 1025 for v in bsc.records.values()),
                str({b: len(v) for b, v in bsc.records.items()})))
    unhandled, mid, outside = 0, 0, 0
    ids = {0: set(), 1: set(), 2: set()}
    for b in bsc.records:
        for rec in bsc.distinct_records(b):
            ins = iter_reachable(D, rec.entries().values(), rec.offset + 8, rec.end)
            for i in ins.values():
                if i.op not in OPCODES and i.op not in (0x09, 0x65, 0x6E):
                    unhandled += 1
                if i.target is not None and i.target not in ins:
                    if rec.offset + 8 <= i.target < rec.end:
                        mid += 1
                    elif not (i.target == rec.end and D[i.target] in (0x00, 0xFF)):
                        outside += 1
                if i.name == 'ACTION' and i.args['type'] in ids:
                    ids[i.args['type']].add(i.args['id'])
                if i.name == 'ACTION_RANDOM':
                    for _, t, x in i.args['choices']:
                        if t in ids:
                            ids[t].add(x)
    out.append(('distinct records', n_rec > 0, str(n_rec)))
    out.append(('no unhandled opcode reachable', unhandled == 0, str(unhandled)))
    out.append(('branch targets on instruction boundaries', mid == 0, str(mid)))
    out.append(('out-of-record targets are END bytes', outside == 0, str(outside)))
    lim = {0: 50, 1: 512, 2: 640}     # command abilities / magic / items (system_message counts)
    for t, s in ids.items():
        if s:
            out.append((f'ACTION type {t} ids within table', max(s) < lim[t] and min(s) >= 0,
                        f'{min(s)}..{max(s)} ({len(s)} distinct) < {lim[t]}'))
    return out


def census(bsc, op, namer=None, boot_path=None, form_path=None):
    """Print every reachable use of ``op`` with its owners (``ffd.bsc.census``)."""
    from ffd.bsc import census as C
    ml = cl = mons = None
    placed = fscripts = None
    if boot_path and os.path.isfile(boot_path):
        from ffd.abilities.parser import parse_magic_android, parse_command_abilities_android
        from ffd.monsters.parser import parse_monsters_android
        with open(boot_path, 'rb') as f:
            boot = f.read()
        mr, cr = parse_magic_android(boot), parse_command_abilities_android(boot)
        if namer:
            for r in mr:
                r['name'] = namer('magic', r['id']) or r['name']
            for r in cr:
                r['name'] = namer('ability', r['id']) or r['name']
        ml, cl = C.action_links(mr, cr)
        mons = {r['id']: (namer('monster', r['id']) if namer else None) or r['name']
                for r in parse_monsters_android(boot)}
    if form_path and os.path.isfile(form_path):
        from ffd.formats.form_bin import parse_form_bin_android
        with open(form_path, 'rb') as f:
            placed, fscripts = C.form_usage(parse_form_bin_android(f.read()))
    sites = C.find_sites(bsc, op)
    key = (lambda s: s.args.get('sub')) if op in (0x09, 0x6E) else (lambda s: None)
    for k, v in C.summarize(sites, key).items():
        print(f'== {sites and [x.name for x in sites if key(x) == k][0]} (sub {k}): {v}')
        for s in sites:
            if key(s) != k:
                continue
            args = ' '.join(f'{n}={x}' for n, x in s.args.items() if n != 'sub')
            own = C.owners(s, monster_names=mons, placed=placed, formation_scripts=fscripts,
                           magic_links=ml, command_links=cl)
            print(f'  bank {s.bank} @{s.pc:#07x} slots {s.slots[0]}' + (f'-{s.slots[-1]}' if len(s.slots) > 1 else '')
                  + f'  {args}  <- ' + ('; '.join(own) or '(no owner)'))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description='Disassemble FFD bsc.dat battle scripts.')
    ap.add_argument('--bsc', default=_first(DEFAULT_BSC), help='path to bsc.dat')
    ap.add_argument('--msd', default=_first(DEFAULT_MSD), help='system_message.msd (names)')
    ap.add_argument('--bank', type=int, default=0)
    ap.add_argument('--id', type=int, action='append', help='script id (repeatable)')
    ap.add_argument('--monster', help='English monster name (bank 0)')
    ap.add_argument('--all', action='store_true', help='every distinct record in --bank (or both)')
    ap.add_argument('--no-bytes', action='store_true')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--validate', action='store_true')
    ap.add_argument('--census', metavar='OP', help='who uses opcode OP (e.g. 0x6e), grouped by sub-op')
    ap.add_argument('--actions', action='store_true', help='JSON: every ACTION / ACTION_RANDOM choice in bank 0 with its TARGET mode (ids only)')
    ap.add_argument('--boot', default=_first(DEFAULT_BOOT), help='boot_data.dat (spell/command links)')
    ap.add_argument('--form', help='form.bin (formation placement)')
    a = ap.parse_args(argv)
    if not a.bsc or not os.path.isfile(a.bsc):
        ap.error('bsc.dat not found; pass --bsc')
    with open(a.bsc, 'rb') as f:
        bsc = parse_bsc(f.read())
    namer, lk = make_namer(a.msd)

    if a.validate:
        res = validate(bsc)
        for name, ok, detail in res:
            print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
        return 0 if all(ok for _, ok, _ in res) else 1

    if a.actions:
        import json
        from ffd.bsc.census import action_census, ACTION_TYPES
        uses = action_census(bsc)
        json.dump({'schema': 'fforacle.bsc-actions/1', 'actions': [
            {'scripts': u.slots, 'pc': u.pc, 'type': ACTION_TYPES.get(u.type, u.type), 'id': u.id,
             'target_mode': u.target_mode, 'weight': u.weight} for u in uses]}, sys.stdout, indent=1)
        print()
        return 0

    if a.census:
        return census(bsc, int(a.census, 0), namer, a.boot, a.form)

    targets = []
    if a.monster:
        if lk is None:
            ap.error('--monster needs system_message.msd (--msd)')
        for i in range(645):
            if (lk.name('Monster', i) or '').lower() == a.monster.lower():
                targets.append((0, i))
        if not targets:
            ap.error(f'no monster named {a.monster!r}')
    for i in a.id or []:
        targets.append((a.bank, i))
    if a.all:
        banks = [a.bank] if '--bank' in (argv or sys.argv) else sorted(bsc.records)
        for b in banks:
            targets += [(b, r.script_id) for r in bsc.distinct_records(b)]
    if not targets:
        ap.error('nothing to do: give --id, --monster, --all or --validate')

    if a.json:
        out = []
        for b, i in targets:
            rec, entries, ins = disassemble_script(bsc, b, i)
            out.append({'bank': b, 'id': i, 'empty_slot': bsc.is_empty_slot(b, i),
                        'record': None if rec is None else {
                            'offset': rec.offset, 'end': rec.end, 'hooks': rec.hooks,
                            'owner_id': rec.script_id, 'shared_ids': rec.shared_ids},
                        'entries': entries,
                        'instructions': [{'pc': x.pc, 'op': x.op, 'name': x.name,
                                          'args': x.args, 'target': x.target,
                                          'bytes': x.raw.hex()} for _, x in sorted(ins.items())]})
        print(json.dumps(out, indent=1, default=str))
        return 0
    for b, i in targets:
        head = ''
        if b == 0 and i < 645 and lk is not None:
            head = f'; monster {i}: {lk.name("Monster", i)}\n'
        if bsc.is_empty_slot(b, i):
            head += f'; NOTE: slot {i} is empty (zero-length) -> the engine runs the next record\n'
        print(head + format_script(bsc, b, i, namer, not a.no_bytes) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
