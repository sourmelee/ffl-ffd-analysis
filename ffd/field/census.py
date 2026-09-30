"""Retail census of how the field starts battles (``battle_resolution.md`` §8.20.1).

Every battle of the Android build goes through **one** op 0x50 — script 11 of common
event 257 (map 10000), whose seven operands are all indirect: bank-2 variables 0..6.
Callers fill bank-2 variables 0..7 (almost always with op 0x6B ``BulkSetVars`` bank 2)
and ``CallEvent(0x101)``.  Event 257 copies bank-2 var 7 into bank-0 var 13 (the
variable ``field_constant.dat`` byte 0x2c names, read by ``GetReferenceBattle(0, 0, 2)``),
bank-2 var 0 into bank-0 var 14 (byte 0x2d), the event reference (257, 0, 5) into
var 60 (byte 0x2e) and the player's x, y, layer into vars 10..12 (bytes 0x29..0x2b), plays
SE 8 unless bank-0 flag 13 is set, calls event 263 (clears the per-battle flags) and
runs op 0x50.

The census reads the scripts before each call in order, ignoring branches (a value
written on one path and changed on another shows as an expression) — DATA, not ARM.
Nothing here is exported: it runs on the user's own files.
"""

from __future__ import annotations

import struct
from collections import Counter

#: reference targets as the event VM names them (GetReference)
REF = {0: 'op', 1: 'flag', 2: 'bool', 3: 'var', 4: 'chara', 5: 'party', 6: 'event',
       7: 'item', 8: 'battle', 0xb: 'etc', 0xe: 'mappos', 0xf: 'rand', 0x11: 'map',
       0x12: 'encount'}
#: the parameters of a battle call (bank-2 variables 0..7)
PARAMS = ('formation', 'bg', 'bg_variant', 'initiative', 'bgm', 'bgm_cmp', 'flags',
          'lost_to_field')
LAUNCHER = 0x101          # common event 257


def _w(s, o):
    return struct.unpack_from('>H', s, o)[0]


def _l(s, o):
    return struct.unpack_from('>i', s, o)[0]


def _events(files):
    from ..android_export.ffsmith_bake import iter_android_maps
    from ..events.android import parse_android_event_pack
    for g, _p, mid, raw in iter_android_maps(files):
        r = parse_android_event_pack(raw)
        if r['parse_error']:
            continue
        for ev in r['events']:
            yield g, mid, ev


def op50_sites(files):
    """{(map, event id, script index, op bytes hex): [groups]} of every op 0x50."""
    out = {}
    for g, mid, ev in _events(files):
        for si, s in enumerate(ev['scripts']):
            if s and s[0] == 0x50:
                out.setdefault((mid, ev['event_id'], si, bytes(s).hex()), []).append(g)
    return out


def battle_calls(files):
    """[{map, event, script, groups, params: 8 values (int or str)}] — every
    ``CallEvent(0x101)`` with the bank-2 variables 0..7 as the preceding scripts of the
    same event leave them ('-' = not written there)."""
    calls = {}
    for g, mid, ev in _events(files):
        cur = {}
        for si, s in enumerate(ev['scripts']):
            if not s:
                continue
            if s[0] == 0x6b and len(s) >= 3 and s[1] == 2:            # BulkSetVars bank 2
                for j in range(s[2]):
                    o = 3 + 6 * j
                    if o + 6 <= len(s) and _w(s, o) < 8:
                        cur[_w(s, o)] = _l(s, o + 2)
            elif s[0] == 0x03 and len(s) >= 17 and _w(s, 3) == 2 and _w(s, 5) < 8:
                tgt, mask, calc = s[1], s[2], _w(s, 7)
                p2, k, i = _w(s, 9), _w(s, 11), _l(s, 13)
                val = i if tgt in (9, 10) else f'{REF.get(tgt, tgt)}({p2},{k},{i})'
                if mask:
                    val = f'{val}[m{mask}]'
                cur[_w(s, 5)] = val if calc == 0 else f"{cur.get(_w(s, 5), '?')} op{calc} {val}"
            elif s[0] == 0x66 and len(s) >= 5 and _w(s, 3) == LAUNCHER:
                key = (mid, ev['event_id'], si)
                c = calls.setdefault(key, {'map': mid, 'event': ev['event_id'], 'script': si,
                                           'groups': set(),
                                           'params': [cur.get(k, '-') for k in range(8)]})
                c['groups'].add(g)
    return list(calls.values())


def summarize(calls) -> Counter:
    """Counts over the call sites (constants only; expressions counted apart)."""
    c = Counter(sites=len(calls))
    for x in calls:
        p = dict(zip(PARAMS, x['params']))
        if all(isinstance(v, int) for v in x['params']):
            c['all parameters constant'] += 1
        fl = p['flags']
        if isinstance(fl, int):
            c['escape forbidden (flags bit0 clear)' if not fl & 1 else 'escape allowed'] += 1
            if fl & 2:
                c['defeat allowed (flags bit1: no Game Over)'] += 1
        ini = p['initiative']
        if isinstance(ini, int) and ini in (1, 2, 3):
            c['forced ' + ('preemptive', 'sneak attack', 'back attack')[ini - 1]] += 1
        if p['lost_to_field'] == 1:
            c['lost_to_field = 1'] += 1
            if isinstance(fl, int) and not fl & 2:
                c['lost_to_field = 1 without defeat allowed (no effect)'] += 1
        if isinstance(p['bgm'], int) and p['bgm'] == p['bgm_cmp']:
            c['keep BGM (bgm == bgm_cmp)'] += 1
    return c
