#!/usr/bin/env python3
"""battle_census.py — what the shipped game actually uses of the reaction / escape engine.

The oracles prove what the *engine* can do; this tool answers the other half of
every finding: **does retail FFD use it?**  It reads the user's own
``boot_data.dat`` (abilities, commands, magic, items), ``bsc.dat`` (battle
scripts) and optionally ``form.bin`` / ``system_message.msd`` and prints a census
of the systems decoded in ``battle_resolution.md`` §8.9 / §8.10:

* **counter** — monsters with a bank-0 counter hook (hook 1), split by whether the
  hook validates a genuine incoming hit (``hits_taken`` +0x1a4) first;
* **reactions** — abilities / equipment that grant Counter % (member modifier 1),
  Cover % (modifier 2), the ambush-prevention modifiers (8 / 9) and the
  after-battle recovery modifiers (15–18); commands whose flags start a Backup
  (bit6) or set act bits;
* **stances** — script sites that set the Backup (state bit23), Runic (state
  bit28) and counter-stance (act bit8) bits;
* **reflect** — reflectable spells (magic flags bit0) vs the explicit exceptions,
  Runic-absorbable spells (bit9), magic specials 5/6/10/11/12/13;
* **escape** — scripts that forbid or force an escape (battle-control bit4,
  phase-5 op ``F2``, the escaped result bit), monster scripts that flee (result
  bit18) and the commands that run them.

Nothing from the game is written out: only counts, ids and names are printed.

    python tools/battle_census.py --boot boot_data.dat --bsc bsc.dat [--form form.bin]
                                 [--msd system_message.msd] [--section counter,reflect]
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.bsc import census as CS                                     # noqa: E402
from ffd.bsc.container import parse_bsc                              # noqa: E402
from ffd.bsc.disasm import iter_reachable                            # noqa: E402
from ffd.jobs.progression import (parse_ability_defs, parse_command_defs)  # noqa: E402

#: member modifier block (+0x138 + 4·type) indices this census cares about.
MODIFIERS = {1: 'Counter % (CheckCounter)', 2: 'Cover % (CheckProtect)',
             8: 'prevent sneak attack % (InitBtlStatus)', 9: 'prevent back attack %',
             15: 'after-battle HP % (self)', 16: 'after-battle MP % (self)',
             17: 'after-battle HP % (party)', 18: 'after-battle MP % (party)'}
#: bank-1 FLAG keys (BSC_SetFlag case 1) worth tracking: key -> (word, bit, meaning).
FLAG_BITS = {0x1017: ('state +0xb8', 23, 'Backup: joins an ally attack (ChrActionStart 200)'),
             0x101c: ('state +0xb8', 28, 'Runic stance (SetMagicTarget draws spells)'),
             0x1019: ('state +0xb8', 25, 'decoy: always picked by random targeting'),
             0x3008: ('act +0xc0', 8, 'parry / counter stance (+0x21c %)'),
             0x2012: ('result +0xbc', 18, 'fled: dies without rewards'),
             0x2010: ('result +0xbc', 16, 'cut down (Zantetsuken death action)')}
#: battle-control (bank 5) keys: BattleClass+0x7de8 bit b / +0x7dec bit b.
CTRL_BITS = {0x0000: 'start: preemptive', 0x0001: 'start: sneak attack', 0x0002: 'start: back attack',
             0x0004: 'start bit4: **escape forbidden**', 0x0006: 'start bit6: no escape SE',
             0x1008: 'result: victory', 0x1009: 'result: defeat', 0x100a: 'result: escaped',
             0x100b: 'result bit11: fade already done (BattleScaduleEscape skips it)',
             0x100e: 'result: roster changed'}
OP_FLAG, OP_IF = 0x07, 0x09
OPS_OF_INTEREST = {0xF0: 'BATTLE_END (phase 6)', 0xF1: 'SCENE_4 (EndBattle at once)',
                   0xF2: 'BATTLE_PHASE_5 (escape)', 0xF3: 'AUTO_OFF (clears the Auto toggle)'}


def load(args):
    boot = open(args.boot, 'rb').read()
    bsc = parse_bsc(open(args.bsc, 'rb').read())
    names = {}
    if args.msd and os.path.exists(args.msd):
        from ffd.text.system_message import parse_system_message_section
        d = open(args.msd, 'rb').read()
        for sec, key in ((6, 'command'), (7, 'item'), (9, 'magic'), (10, 'ability'), (13, 'monster')):
            try:
                recs = parse_system_message_section(d, sec)
            except Exception:
                continue
            step = 2 if sec != 13 else 1
            names[key] = {i: (r[step] or r[0]) for i, r in enumerate(recs)}
    forms = {}
    if args.form and os.path.exists(args.form):
        from ffd.formats.form_bin import parse_form_bin_android
        forms = parse_form_bin_android(open(args.form, 'rb').read())
    return boot, bsc, names, forms


def _name(names, kind, i):
    return (names.get(kind) or {}).get(i, '?')


def _records(bsc, bank):
    """[(record, [script ids], {pc: instruction})] for every distinct record."""
    slots = CS.slot_map(bsc, bank)
    out = []
    for rec in bsc.distinct_records(bank):
        ins = iter_reachable(bsc.data, rec.entries().values(), rec.offset + 8, rec.end)
        out.append((rec, sorted(slots[rec.offset]), ins))
    return out


def _hook_body(bsc, rec, hook):
    """Instructions reachable from one hook entry only."""
    h = rec.hooks[hook]
    if h < 0:
        return {}
    return iter_reachable(bsc.data, [rec.offset + 2 * hook + h], rec.offset + 8, rec.end)


# ------------------------------------------------------------------ sections ---

def census_counter(boot, bsc, names, forms):
    print('== counter hooks (bank-0 hook 1) ==')
    placed = CS.form_usage(forms)[0] if forms else None
    total = hits = uncond = 0
    rows = []
    for rec, ids, _ins in _records(bsc, 0):
        if rec.hooks[1] < 0:
            continue
        total += 1
        body = _hook_body(bsc, rec, 1)
        # does the hook check that a real hit landed? (IF status field 7 = +0x1a4,
        # or IF_HIT_BY / IF on the last attacker), before any ACTION
        checks = False
        for pc in sorted(body):                    # IF_STATUS on field 7 (hits taken, +0x1a4)
            i = body[pc]                           # or IF_HIT_BY, before the first ACTION
            if i.op == 0x64:
                break
            if i.op == OP_IF and (i.name == 'IF_HIT_BY'
                                  or (i.name == 'IF_STATUS' and i.args.get('field') == 7)):
                checks = True
                break
        hits += checks
        uncond += not checks
        who = [f'{s} {_name(names, "monster", s)}' for s in ids[:4]]
        rows.append((ids[0], checks, ', '.join(who) + ('…' if len(ids) > 4 else ''),
                     'placed' if placed is None or ids[0] in placed else 'unused'))
    for sid, checks, who, place in sorted(rows):
        print(f'  {"hit-checked" if checks else "unconditional"}  [{place}] {who}')
    print(f'  → {total} distinct records with a counter hook; {hits} validate the incoming hit, '
          f'{uncond} react to anything that set the reaction bit (result bit23).')


def census_flags(boot, bsc, names, forms):
    print('\n== reaction / escape flag sites in bsc.dat ==')
    ml, cl = None, None
    try:
        from ffd.abilities.parser import parse_magic_android, parse_command_abilities_android
        ml, cl = CS.action_links(parse_magic_android(boot), parse_command_abilities_android(boot))
    except Exception:
        pass
    found = defaultdict(list)
    for bank in (0, 1):
        for rec, ids, ins in _records(bsc, bank):
            for pc in sorted(ins):
                i = ins[pc]
                key = i.args.get('key')
                if i.op == OP_FLAG and i.args.get('bank') == 1 and (key & 0xFFFF) in FLAG_BITS:
                    found[('flag1', key & 0xFFFF, i.args.get('mode'))].append((bank, ids))
                elif i.op == OP_FLAG and i.args.get('bank') == 5 and (key & 0xFFFF) in CTRL_BITS:
                    found[('ctrl', key & 0xFFFF, i.args.get('mode'))].append((bank, ids))
                elif i.op in OPS_OF_INTEREST:
                    found[('op', i.op, 0)].append((bank, ids))
    def owners(sites):
        out = []
        for bank, ids in sites:
            for s in ids[:3]:
                if bank == 0:
                    out.append(f'monster {s} {_name(names, "monster", s)}' if s < 1000 else f'formation script {s}')
                else:
                    tag = [f'{k} {n}' for links, k in ((ml, 'magic'), (cl, 'command'))
                           for i, n in (links or {}).get(s, [])]
                    out.append(f'bank1 {s}' + (f' ({", ".join(tag[:2])})' if tag else ''))
        return sorted(set(out))
    for (kind, key, mode), sites in sorted(found.items()):
        if kind == 'flag1':
            word, bit, what = FLAG_BITS[key]
            label = f'FLAG bank1 0x{key:04x} = {"on" if mode == 0 else "off" if mode == 1 else mode} ({word} bit{bit}: {what})'
        elif kind == 'ctrl':
            label = f'FLAG bank5 0x{key:04x} = {"on" if mode == 0 else "off" if mode == 1 else mode} ({CTRL_BITS[key]})'
        else:
            label = f'op 0x{key:02X} {OPS_OF_INTEREST[key]}'
        who = owners(sites)
        print(f'  {label}: {len(sites)} site(s) — {", ".join(who[:6])}{"…" if len(who) > 6 else ""}')


def census_abilities(boot, bsc, names, forms):
    print('\n== abilities / equipment that feed the reaction modifiers ==')
    defs = parse_ability_defs(boot)
    by_mod = defaultdict(list)
    for a in defs:
        for t, v in (a.mod1, a.mod2):
            if t in MODIFIERS and v:
                by_mod[t].append((a.id, _name(names, 'ability', a.id) or a.name, v, a.command))
    for t, what in MODIFIERS.items():
        rows = by_mod.get(t, [])
        print(f'  modifier {t:2d} {what}: ' + (', '.join(f'{n} (+{v}%)' for _i, n, v, _c in rows) or 'no ability'))
    try:
        from ffd.items.parser import parse_items_android
        items = parse_items_android(boot)
    except Exception:
        items = []
    for t, what in MODIFIERS.items():
        rows = [(it['id'], _name(names, 'item', it['id']), it['body'][42])
                for it in items if len(it['body']) > 42 and it['body'][41] == t and it['body'][42]]
        if rows:
            print(f'  modifier {t:2d} from equipment: ' + ', '.join(f'{n} (+{v}%)' for _i, n, v in rows))
    cmds = parse_command_defs(boot)
    print('  commands granted by abilities: ' + ', '.join(
        f'{a.command}:{_name(names, "command", a.command)}' for a in defs
        if a.command in (29, 32, 33, 36, 39, 44)) or '  (none)')
    bit6 = [c for c in cmds if c.flags24 >> 6 & 1]
    print(f'  command flags bit6 (Backup: allies with state bit23 join in): '
          + (', '.join(f'{c.id} {_name(names, "command", c.id)}' for c in bit6) or 'none'))
    for bit, what in ((12, 'act bit11'), (13, 'act bit12'), (14, 'act bit15'),
                      (15, 'act bit18'), (11, 'blocked at 3 Focus charges')):
        rows = [c for c in cmds if c.flags24 >> bit & 1]
        print(f'  command flags bit{bit:<2d} ({what}): '
              + (', '.join(f'{c.id} {_name(names, "command", c.id)}' for c in rows) or 'none'))


def census_magic(boot, bsc, names, forms):
    from ffd.abilities.parser import parse_magic_android
    mgc = parse_magic_android(boot)
    print('\n== reflect / Runic / special spells ==')
    refl = norefl = 0
    cat_no = defaultdict(list)
    runic = []
    specials = defaultdict(list)
    for m in mgc:
        b = m['body']
        if len(b) < 37:
            continue
        flags = (b[35] << 8) | b[36]
        cat = b[0]
        nm = _name(names, 'magic', m['id']) or m['name']
        if flags & 1:
            refl += 1
        else:
            norefl += 1
            cat_no[cat].append((m['id'], nm))
        if flags >> 9 & 1:
            runic.append((m['id'], nm))
        if b[27]:
            specials[b[27]].append((m['id'], nm))
    print(f'  reflectable (flags bit0): {refl} of {refl + norefl} spells; not reflectable: {norefl}')
    for cat in sorted(cat_no):
        rows = cat_no[cat]
        print(f'    category {cat:2d}: {len(rows)} unreflectable — '
              + ', '.join(n for _i, n in rows[:10]) + ('…' if len(rows) > 10 else ''))
    print(f'  Runic-absorbable (flags bit9): {len(runic)} — '
          + ', '.join(n for _i, n in runic[:14]) + ('…' if len(runic) > 14 else ''))
    for sp in sorted(specials):
        rows = specials[sp]
        print(f'  special {sp:2d}: {len(rows)} — ' + ', '.join(f'{i} {n}' for i, n in rows[:8])
              + ('…' if len(rows) > 8 else ''))
    print('  (specials 1 HP full · 2 MP full · 3 both · 4 dispel · 5 forced status · 6 Libra · '
          '10 Self-Destruct · 11 chain explosion · 12 revive reserves · 13 no-damage marker)')


def census_items(boot, bsc, names, forms):
    try:
        from ffd.items.parser import parse_items_android
    except Exception:
        return
    items = parse_items_android(boot)
    print('\n== item use flags (battle) ==')
    bits = Counter()
    rows4, rows6 = [], []
    for it in items:
        b = it['body']
        if len(b) < 21:
            continue
        use = (b[13] << 8) | b[14]
        fl = (b[19] << 8) | b[20]
        for k in range(16):
            if use >> k & 1:
                bits[k] += 1
        if use >> 4 & 1:
            rows4.append((it['id'], _name(names, 'item', it['id'])))
        if fl >> 6 & 1:
            rows6.append((it['id'], _name(names, 'item', it['id'])))
    print('  use_flags bit counts: ' + ', '.join(f'bit{k}={n}' for k, n in sorted(bits.items())))
    print(f'  bit4 (consumed when used in battle): {len(rows4)} — '
          + ', '.join(n for _i, n in rows4[:12]) + ('…' if len(rows4) > 12 else ''))
    print(f'  item flags (+0x26) bit6 (item use sets BC+0x7df0 bit1): {len(rows6)} — '
          + ', '.join(n for _i, n in rows6[:12]) + ('…' if len(rows6) > 12 else ''))


def census_escape(boot, bsc, names, forms):
    print('\n== escape ==')
    if forms:
        n = sum(len(v) for v in forms.values())
        auto = sum(1 for v in forms.values() for r in v.values() if r.get('no_escape'))
        print(f'  form.bin: {n} formations; {auto} set the first record byte '
              f'(clears the Auto-battle toggle — it is NOT a no-escape flag, see contradictions)')
    from ffd.abilities.parser import parse_command_abilities_android
    cmds = parse_command_abilities_android(boot)
    for cid in (29, 30, 31, 28):
        c = cmds[cid]
        sid = ((c['body'][20] << 8) | c['body'][21]) - 1
        print(f'  command {cid} {_name(names, "command", cid) or c["name"]}: bank-1 script {sid}')
    defs = parse_ability_defs(boot)
    holders = [(a.id, _name(names, 'ability', a.id) or a.name) for a in defs if a.command == 29]
    print('  abilities granting Flee (command 29): '
          + (', '.join(f'{i} {n}' for i, n in holders) or 'none'))


SECTIONS = {'counter': census_counter, 'flags': census_flags, 'abilities': census_abilities,
            'magic': census_magic, 'items': census_items, 'escape': census_escape}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--boot', default=os.environ.get('FFD_BOOT', 'boot_data.dat'))
    ap.add_argument('--bsc', default=os.environ.get('FFD_BSC', 'bsc.dat'))
    ap.add_argument('--form', default=os.environ.get('FFD_FORM'))
    ap.add_argument('--msd', default=os.environ.get('FFD_MSD'))
    ap.add_argument('--section', default=','.join(SECTIONS))
    args = ap.parse_args(argv)
    boot, bsc, names, forms = load(args)
    for s in args.section.split(','):
        SECTIONS[s.strip()](boot, bsc, names, forms)
    return 0


if __name__ == '__main__':
    sys.exit(main())
