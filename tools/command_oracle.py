#!/usr/bin/env python3
"""Differential oracle for the battle command menu, Memorandom and the Recollect
"Memory" pool (``ffd.battle.commands``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under
Unicorn (``tools/arm_harness.py`` via ``tools/battle_oracle.py``) on random
synthetic GameClass / BattleClass images and compares every written byte, the
return value, RNG draws and the out-of-scope call sequence with the Python
models.  Nothing from the binary is stored.

    python tools/command_oracle.py diff --n 2000
    python tools/command_oracle.py diff --cases btlability,mklist
    python tools/command_oracle.py export-vectors      # tests/fixtures/command_oracle_vectors.json

Routines: BattleClass::SetBtlPlayerAbility, IsAbilityUse, CheckBattleMenuCommand,
StartSelectCommand; GameClass::MakeListToCommand, IsMagicLearn(MEMBER_STATUS&,int),
CreateMemberSelectAbilityList (native callee), IsAbilityLearn, SetMemory / GetMemory /
CheckMemory; MenuClass::UpdateMemoryParam; FieldClass::SetPartyMemoryParam.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from battle_oracle import BattleOracle, NATIVE as BATTLE_NATIVE, demangle, A_GETRAND  # noqa: E402
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.battle import actor as A  # noqa: E402
from ffd.battle import commands as C  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402
from ffd.battle.cint import s32  # noqa: E402

NATIVE = BATTLE_NATIVE + (
    '_ZN9GameClass29CreateMemberSelectAbilityListER13MEMBER_STATUSb',
    '_ZN9GameClass21GetPassiveAbilityDataEi',
    '_ZN9GameClass21GetCommandAbilityDataEi',
    '_ZN11BattleClass12IsAbilityUseER6BTLACTi',
    '_ZN9GameClass12IsMagicLearnER13MEMBER_STATUSi',
    '_ZN9GameClass9SetMemoryEii', '_ZN9GameClass9GetMemoryEi', '_ZN9GameClass11CheckMemoryEi',
)

SYM = {
    'btlability': '_ZN11BattleClass19SetBtlPlayerAbilityER6BTLACT',
    'abiluse': '_ZN11BattleClass12IsAbilityUseER6BTLACTi',
    'menucmd': '_ZN11BattleClass22CheckBattleMenuCommandER6BTLACT',
    'selcmd': '_ZN11BattleClass18StartSelectCommandEb',
    'mklist': '_ZN9GameClass17MakeListToCommandER13MEMBER_STATUSibb',
    'mlearn': '_ZN9GameClass12IsMagicLearnER13MEMBER_STATUSi',
    'alearn': '_ZN9GameClass14IsAbilityLearnEii',
    'set': '_ZN9GameClass9SetMemoryEii',
    'get': '_ZN9GameClass9GetMemoryEi',
    'check': '_ZN9GameClass11CheckMemoryEi',
    'memedit': '_ZN9MenuClass17UpdateMemoryParamEv',
    'partymem': '_ZN10FieldClass19SetPartyMemoryParamEiib',
}

#: stub name -> number of integer arguments after ``this`` recorded in the trace
HOOK_ARGS = {'GameClass::AddItem': 2, 'GameClass::SetMemberEquipStatus': 1,
             'StartSelectTarget': 1, 'StartBattleMenuSkill': 2, 'EndBattleMenu': 1,
             'StartBattleMenu': 0}
SKIP = (A_GETRAND, 'memset')

ABIL = HEAP + 0x1E0000
CMDS = HEAP + 0x1E8000
INV = HEAP + 0x1F0000
CNT = HEAP + 0x1F1000
LINKS = HEAP + 0x1F2000
MENU_CLASS = 0x34460        # MenuClass inside GameClass
FIELD_CLASS = 0x350d0       # FieldClass inside GameClass
ACTOR_SLOT = 2


class CommandOracle(BattleOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE)

        def memset(args):
            self.write(args[0], bytes([args[1] & 0xFF]) * (args[2] & 0xFFFFFFFF))
            return args[0]
        self.retval['memset'] = memset

    def install_game(self, gs: C.GameState, actor=None, menu=None):
        self.reset()
        gc = self.GC
        for i, m in gs.members.items():
            self.write(self.member(i), m.b)
        self.w32(gc + 0x1a17c, gs.member_count)
        self.w64(gc + 0x34410, ABIL)
        self.w32(gc + 0x34408, gs.ability_count)
        for i, a in gs.abilities.items():
            self.write(ABIL + i * C.ABILITY_SIZE, a.b)
        self.w64(gc + 0x343e8, CMDS)
        for i, c in gs.commands.items():
            self.write(CMDS + i * C.COMMAND_SIZE, c.b)
        for i, it in gs.items.items():
            self.write(self.item(i), it.b)
        self.w32(gc + 0x343e0, gs.magic_count)
        for i, mg in gs.magic.items():
            self.write(self.magic(i), mg.b)
        self.w64(gc + 0x25340, INV)
        self.write(INV, struct.pack('<640i', *gs.inventory))
        self.w64(gc + 0x25338, CNT)
        for i, n in gs.counts.items():
            self.w32(CNT + 4 * i, n)
        self.w32(gc + 0x21730, gs.bag_side)
        for s, v in gs.bag_abilities.items():
            self.write(gc + 0x214f4 + s * 0x10, v)
        for s, v in gs.bag_magic.items():
            self.write(gc + 0x21494 + s * 0x20, v)
        blob = struct.pack('>H', len(gs.magic_links)) + b''.join(struct.pack('>HH', a, b)
                                                                  for a, b in gs.magic_links)
        self.write(LINKS, blob)
        self.w64(gc + 0x4de68, LINKS)
        for k in range(5):
            self.w32(gc + 0x4deb4 + 4 * k, gs.memory[k])
        self.w32(gc + 0x21528, gs.pool_count)
        self.write(gc + 0x2152c, struct.pack('<128i', *gs.pool))
        self._used = self.rand_sequence(gs.rng.raw)
        if actor is not None:
            self.write(self.actor(ACTOR_SLOT), actor.b)
        if menu is not None:
            self.write(self.BC + C.MenuState.BASE, menu.b)

    def trace(self):
        out = []
        for n, args in self.calls:
            if n in SKIP:
                continue
            name = demangle(n)
            out.append([name] + [s32(args[1 + i] & 0xFFFFFFFF) for i in range(HOOK_ARGS.get(name, 0))])
        return out


# ------------------------------------------------------------ generators ---

def _bits(r, nbytes, p=0.25):
    return bytes(sum(1 << k for k in range(8) if r.random() < p) for _ in range(nbytes))


def rand_game(r) -> C.GameState:
    gs = C.GameState(A.Rng([r.getrandbits(32) for _ in range(32)]))
    gs.ability_count = r.choice([r.randint(3, 40), r.randint(3, 40), r.randint(120, 140)])
    for aid in range(min(gs.ability_count, 0x88)):
        ab = C.Ability()
        ab.category = r.choice([0, 0, 1, 2, 3, 4])
        ab.priority = r.randint(0, 4)
        ab.command = r.choice([0, r.randint(1, 49), r.randint(1, 63)])
        ab.flags130 = r.choice([0, 0, 0, 4, 8, 1])
        gs.abilities[aid] = ab
    for cid in range(50):
        c = C.Command()
        c.status_block = r.choice([0, 0, 1 << r.randint(0, 15), r.getrandbits(16) - 0x8000])
        c.weapon_types = r.choice([0, 0, 0, r.getrandbits(16) - 0x8000, 1 << r.randint(0, 15)])
        c.target_class = r.choice([0, 0, r.randint(1, 255)])
        c.menu_mode = sum(1 << k for k in (0, 2, 8, 10, 11, 12, 13) if r.random() < 0.35)
        c.category_mask = r.choice([1, r.getrandbits(20), 1 << r.randint(0, 19), r.getrandbits(4) << 1])
        c.flags = sum(1 << k for k in (0, 5, 10, 11) if r.random() < 0.25)
        c.menu_flags = r.choice([0, 8, r.getrandbits(8)])
        gs.commands[cid] = c
    for _ in range(r.randint(0, 30)):
        it = A.Item()
        it.type = r.choice([0, 0, r.randint(1, 23), r.randint(24, 30), 0x0f])
        it.put(0x20, r.getrandbits(16) & r.choice([0xffff, 0x1c4, 0x04, 0x40]), 'u16')
        gs.items[r.randint(1, 639)] = it
    gs.magic_count = r.randint(0, 64)
    for sid in range(gs.magic_count):
        mg = A.Magic()
        mg.category = r.choice([0, r.randint(1, 13), r.randint(1, 19), 12, 13, 14, 255])
        gs.magic[sid] = mg
    ids = list(gs.items) + [r.randint(1, 639) for _ in range(3)]
    for _ in range(r.randint(0, 40)):
        gs.inventory[r.randint(0, 639)] = r.choice(ids)
    for iid in ids:
        gs.counts[iid] = r.choice([0, 1, r.randint(1, 99), -1])
    gs.bag_side = r.randint(0, 1)
    for s in (0, 1):
        gs.bag_abilities[s] = _bits(r, 16, r.choice([0, 0.1, 0.4]))
        gs.bag_magic[s] = _bits(r, 32, r.choice([0, 0.1, 0.3]))
    for _ in range(r.randint(0, 6)):
        a = r.randint(1, max(1, gs.magic_count + 4))
        b = r.randint(0, a - 1) if a > 0 else 0
        gs.magic_links.append((a, b))                 # b < a: no cycles
    gs.memory = [r.choice([10, r.randint(0, 300), 255, 254]) for _ in range(5)]
    gs.pool_count = r.choice([0, r.randint(0, 128)])            # stale select list
    gs.pool = [r.choice([0, r.randint(-1, 200)]) for _ in range(128)]
    gs.member_count = r.randint(0, 8)
    for i in range(8):
        m = A.Member()
        m.put(0x30, r.choice([i, i, r.randint(0, 7)]), 'i8')
        m.b[0x5c:0x7c] = _bits(r, 32, r.choice([0, 0.2, 0.5]))
        m.b[0x9c:0xac] = _bits(r, 16, r.choice([0, 0.2, 0.5]))
        m.set32(0xac, r.choice([0, 0, r.getrandbits(32)]))
        m.b[0x2b4:0x2f4] = _bits(r, 64, r.choice([0, 0.3, 0.8]))
        n = r.randint(0, 12)
        m.put(0x412, r.choice([n, n, -r.randint(1, 3)]), 'i16')
        for k in range(12):
            m.put(0x414 + 2 * k, r.choice([0, r.randint(1, 49), r.randint(-8, 70)]), 'i16')
        gs.members[i] = m
    return gs


def rand_actor(r, gs) -> A.Btlact:
    a = A.Btlact()
    a.set32(0x10, r.choice([r.randint(0, 7), r.randint(0, 7), -1]))
    a.set32(0xb4, r.choice([0, 0, r.getrandbits(16), 1 << r.randint(0, 15)]))
    a.set32(0xb8, sum(1 << k for k in (17, 19) if r.random() < 0.3))
    a.set32(0x1fc, r.randint(0, 4))
    ids = list(gs.items) or [1]
    a.set32(0x164, r.choice([-1, 0, r.choice(ids), r.randint(0, 700)]))
    a.set32(0x168, r.choice([-1, 0, r.choice(ids), r.randint(0, 700)]))
    a.set32(0xc0, (r.getrandbits(32) & r.choice([0, 0xffffffff])) & ~0x60000000
            | (r.choice([0, 1, 2, 3]) << 29))
    npick = r.randint(0, 4)
    a.set32(0x3f4, npick)
    valid = [x for x in range(3, min(gs.ability_count, 0x80))] or [3]
    for k in range(4):
        a.set32(0x3f8 + 4 * k, r.choice(valid) if k < npick else 0xffffffff)
    for o in range(0x2b4, 0x3b4, 4):
        a.set32(o, r.getrandbits(32))
    a.b[0x3b4:0x3f4] = _bits(r, 0x40, 0.5)
    a.set32(0x478, r.randint(0, 3))
    a.b[0x48c:0x490] = bytes([r.getrandbits(8) for _ in range(4)])
    return a


def rand_menu_actor(r, gs) -> A.Btlact:
    """An actor whose command list SetBtlPlayerAbility could have produced."""
    a = rand_actor(r, gs)
    n = r.randint(0, 10)
    cmds = [r.choice([r.randint(0, 49), r.randint(0, 63)]) for _ in range(n)]
    for o in range(0x2b4, 0x3b4, 4):
        a.set32(o, 0xffffffff)
    for k, c in enumerate(cmds):
        a.set32(0x2b4 + 4 * k, c)
    return a


# -------------------------------------------------------------- cases ---

#: how the return register is read: void routines leave garbage in x0
RTYPE = {'btlability': 'void', 'menucmd': 'void', 'selcmd': 'void', 'memedit': 'void',
         'partymem': 'void', 'abiluse': 'bool', 'mlearn': 'bool', 'alearn': 'bool', 'mklist': 'int'}


#: GameState parts each routine can read (the rest is dropped to keep vectors small)
READS = {
    'btlability': {'members', 'abilities', 'bag_abilities', 'pool'},
    'abiluse': {'commands', 'items'},
    'menucmd': {'commands', 'items'},
    'selcmd': {'commands'},
    'mklist': {'members', 'commands', 'items', 'magic', 'inventory', 'bag_magic', 'links'},
    'mlearn': {'members', 'magic', 'bag_magic', 'links'},
    'alearn': {'members', 'bag_abilities'},
    'memory': set(), 'memedit': {'inventory'}, 'partymem': set(),
}


def prune(gs, name, meta, actor=None):
    keep = READS[name]
    if 'members' not in keep:
        gs.members = {}
    else:
        idx = meta['idx'] if 'idx' in meta else (actor.i32(0x10) if actor is not None else -1)
        need = set()
        if idx in gs.members:
            need = {idx, gs.members[idx].get(0x30, 'i8')}
        gs.members = {k: v for k, v in gs.members.items() if k in need}
    if name == 'menucmd' and actor is not None:
        used = set()
        off = 0x2b4
        while actor.i32(off) >= 0:
            used.add(actor.i32(off))
            off += 4
        gs.commands = {k: v for k, v in gs.commands.items() if k in used}
    if 'abilities' not in keep:
        gs.abilities, gs.ability_count = {}, 0
    if 'commands' not in keep:
        gs.commands = {}
    elif 'cmd' in meta:
        gs.commands = {meta['cmd']: gs.commands[meta['cmd']]} if meta['cmd'] in gs.commands else {}
    if 'items' not in keep:
        gs.items = {}
    if 'magic' not in keep:
        gs.magic, gs.magic_count = {}, 0
    if 'inventory' not in keep:
        gs.inventory, gs.counts = [0] * 640, {}
    elif name == 'memedit':
        gs.inventory = [v if k == meta['cursor'] else 0 for k, v in enumerate(gs.inventory)]
        gs.counts = {}
    if 'bag_abilities' not in keep:
        gs.bag_abilities = {}
    if 'bag_magic' not in keep:
        gs.bag_magic = {}
    if 'links' not in keep:
        gs.magic_links = []
    if 'pool' not in keep:
        gs.pool_count, gs.pool = 0, [0] * 128
    if name not in ('btlability',):
        gs.rng.raw = []


def _run(o, name, gs, actor, menu, meta, call, post=None):
    prune(gs, name, meta, actor)
    state = V.encode_game(gs, actor, menu)
    o.install_game(gs, actor, menu)
    ret = call()
    rt = RTYPE.get(name) or {'set': 'int', 'get': 'int', 'check': 'bool'}[meta['op']]
    ret = 0 if rt == 'void' else (ret & 0xFF if rt == 'bool' else ret & 0xFFFFFFFF)
    if post:
        post()
    gc = o.GC
    members = {}
    for i in gs.members:
        m0 = V.unruns(state['members'][str(i)], A.MEMBER_SIZE)
        members[str(i)] = V.changed(m0, o.read(o.member(i), A.MEMBER_SIZE))
    pool = V._trim([s32(o.r32(gc + 0x21528))] + list(struct.unpack('<128i', o.read(gc + 0x2152c, 512))))
    cnt = s32(o.r32(gc + 0x17654))
    lst = list(struct.unpack(f'<{max(cnt, 0)}i', o.read(gc + 0x1766c, 4 * max(cnt, 0)))) \
        if name == 'mklist' else []
    expect = {
        'ret': s32(ret), 'rand_used': len(o._used), 'hooks': o.trace(), 'members': members,
        'pool': pool, 'list': lst if name == 'mklist' else None,
        'memory': [s32(o.r32(gc + 0x4deb4 + 4 * k)) for k in range(5)],
        'actor': V.changed(V.unruns(state['actor'], A.BTLACT_SIZE),
                           o.read(o.actor(ACTOR_SLOT), A.BTLACT_SIZE)) if actor is not None else None,
        'menu': V.changed(V.unruns(state['menu'], C.MenuState.SIZE),
                          o.read(o.BC + C.MenuState.BASE, C.MenuState.SIZE)) if menu is not None else None,
    }
    vec = {'case': name, 'routine': V._game_calls()[name][0], 'args': meta, 'state': state,
           'expect': expect}
    ok, probs = V.replay_game(vec)
    return ok, probs, vec


def case_btlability(o, r):
    gs = rand_game(r)
    a = rand_actor(r, gs)
    return _run(o, 'btlability', gs, a, None, {},
                lambda: o.call(SYM['btlability'], o.BC, o.actor(ACTOR_SLOT)))


def case_abiluse(o, r):
    gs = rand_game(r)
    a = rand_actor(r, gs)
    cmd = r.randint(0, 49)
    return _run(o, 'abiluse', gs, a, None, {'cmd': cmd},
                lambda: o.call(SYM['abiluse'], o.BC, o.actor(ACTOR_SLOT), cmd))


def case_menucmd(o, r):
    gs = rand_game(r)
    a = rand_menu_actor(r, gs)
    menu = C.MenuState(bytes(r.getrandbits(8) for _ in range(C.MenuState.SIZE)))
    menu.b[0x0d] = 0                               # no widget: list part only
    return _run(o, 'menucmd', gs, a, menu, {},
                lambda: o.call(SYM['menucmd'], o.BC, o.actor(ACTOR_SLOT)))


def case_selcmd(o, r):
    gs = rand_game(r)
    a = rand_actor(r, gs)
    menu = C.MenuState()
    menu.set32(0x28, r.randint(0, 49))
    if r.random() < 0.3:
        gs.commands[menu.i32(0x28)].flags |= 0x400

    def call():
        o.w64(o.BC + 0x6e20, o.actor(ACTOR_SLOT))
        return o.call(SYM['selcmd'], o.BC, 1)
    return _run(o, 'selcmd', gs, a, menu, {}, call, post=lambda: o.w64(o.BC + 0x6e20, 0))


def case_mklist(o, r):
    gs = rand_game(r)
    idx = r.randint(0, 7)
    cmd = r.choice([0, r.randint(1, 49)])
    p3, p4 = r.random() < 0.3, r.random() < 0.4
    meta = {'idx': idx, 'cmd': cmd, 'p3': int(p3), 'p4': int(p4)}
    return _run(o, 'mklist', gs, None, None, meta,
                lambda: o.call(SYM['mklist'], o.GC, o.member(idx), cmd, int(p3), int(p4)))


def case_mlearn(o, r):
    gs = rand_game(r)
    idx = r.randint(0, 7)
    links = [a for a, _b in gs.magic_links] or [0]
    spell = r.choice([r.randint(0, 255), r.randint(0, max(1, gs.magic_count + 4)), r.randint(256, 400),
                      r.choice(links), r.choice(links)])
    if r.random() < 0.5 and 0 < spell < 256:          # learned only through a link?
        b = r.randint(0, spell - 1)
        gs.magic_links.insert(r.randint(0, len(gs.magic_links)), (spell, b))
        mg = gs.magic.setdefault(spell, A.Magic())
        mg.category = r.choice([0, 1, 12, 13, 14, 255])
        owner = gs.members[gs.members[idx].get(0x30, 'i8')]
        for buf in (owner.b, ):
            buf[0x5c + (spell >> 3)] &= ~(1 << (spell & 7)) & 0xFF
            buf[0x5c + (b >> 3)] |= 1 << (b & 7)
        gs.bag_magic[gs.bag_side] = bytes(32)
    return _run(o, 'mlearn', gs, None, None, {'idx': idx, 'spell': spell},
                lambda: o.call(SYM['mlearn'], o.GC, o.member(idx), spell))


def case_alearn(o, r):
    gs = rand_game(r)
    idx = r.randint(0, 7)
    aid = r.choice([r.randint(0, 127), r.randint(0, 127), r.randint(128, 300)])
    return _run(o, 'alearn', gs, None, None, {'idx': idx, 'aid': aid},
                lambda: o.call(SYM['alearn'], o.GC, idx, aid))


def case_memory(o, r):
    gs = rand_game(r)
    op = r.choice(['set', 'set', 'get', 'check'])
    k = r.randint(0, 4)
    v = r.choice([r.randint(-300, 300), r.randint(-20, 20), 0x7fffffff])
    return _run(o, 'memory', gs, None, None, {'op': op, 'k': k, 'v': v},
                lambda: o.call(SYM[op], o.GC, k, v))


def case_memedit(o, r):
    gs = rand_game(r)
    cursor = r.randint(0, 639)
    deltas = [r.choice([0, 0, 3 * r.randint(1, 20), 30 * r.randint(1, 5), -r.randint(0, 9)]) for _ in range(5)]
    used = r.randint(0, 20)

    def call():
        mc = o.GC + MENU_CLASS
        o.w32(mc + 0x28, cursor)
        for k in range(5):
            o.w32(mc + 0x870 + 4 * k, deltas[k])
        o.w32(mc + 0x884, used)
        return o.call(SYM['memedit'], mc)
    return _run(o, 'memedit', gs, None, None, {'cursor': cursor, 'deltas': deltas, 'used': used}, call)


def case_partymem(o, r):
    gs = rand_game(r)
    k = r.randint(0, 4)
    v = r.choice([r.randint(0, 300), 10, r.randint(-50, 50)])
    ab = r.random() < 0.5
    return _run(o, 'partymem', gs, None, None, {'k': k, 'v': v, 'abs': int(ab)},
                lambda: o.call(SYM['partymem'], o.GC + FIELD_CLASS, k, v, int(ab)))


CASES = {'btlability': case_btlability, 'abiluse': case_abiluse, 'menucmd': case_menucmd,
         'selcmd': case_selcmd, 'mklist': case_mklist, 'mlearn': case_mlearn, 'alearn': case_alearn,
         'memory': case_memory, 'memedit': case_memedit, 'partymem': case_partymem}
EXPORT_N = {'btlability': 30, 'mklist': 20, 'menucmd': 16, 'abiluse': 16, 'selcmd': 12,
            'mlearn': 16, 'alearn': 8, 'memory': 16, 'memedit': 10, 'partymem': 10}


def cmd_diff(o, args):
    names = args.cases.split(',') if args.cases else list(CASES)
    r = random.Random(args.seed)
    bad_total = 0
    for name in names:
        bad, first = 0, None
        for i in range(args.n):
            ok, probs, _vec = CASES[name](o, r)
            if not ok:
                bad += 1
                first = first or (i, probs)
        bad_total += bad
        print(f'{name:10s} {args.n - bad:6d}/{args.n} match'
              + (f'   first mismatch #{first[0]}: {first[1][:3]}' if first else ''))
    return bad_total


def cmd_export(o, args):
    import hashlib
    r = random.Random(args.seed)
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': 'fforacle.battle.command_menu/1', 'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android command-menu / '
                    'Memorandom / Memory routines (libjniproxy.so arm64 under Unicorn, '
                    'tools/command_oracle.py). No game data. Replay: ffd.battle.vectors.replay_game.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        for _ in range(EXPORT_N[name]):
            ok, probs, vec = fn(o, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=1000)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20260922)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'command_oracle_vectors.json'))
    args = ap.parse_args(argv)
    if not HAVE_DEPS:
        sys.exit('needs `pip install unicorn pyelftools`')
    o = CommandOracle(args.so)
    if args.cmd == 'diff':
        sys.exit(1 if cmd_diff(o, args) else 0)
    cmd_export(o, args)


if __name__ == '__main__':
    main()
