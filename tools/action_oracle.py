#!/usr/bin/env python3
"""action_oracle.py — whole actions of the ORIGINAL FFD battle engine under emulation.

The next level above ``battle_oracle.py`` (whose harness, state installer and
readers this tool reuses — see ``docs/development/arm_oracle.md``): instead of one
routine, it runs the original ``BattleClass::BattleScadule`` **frame after frame**
from a synthetic battle state in which an action, a battle script or a reaction is
pending, with every gameplay routine executed natively (the frame driver, the
action step machines, targeting, Cover, Reflect, hit/damage/status, commit/apply,
death, the scheduler pass with CheckCounter) and only presentation stubbed
(animation, effects, palettes, sound, messages, sprite movement — ``MovePos``'s
"movement started" result is an input, like the RNG).  It stops a few frames after
the battle is quiet again and compares the whole outcome with the model
(:mod:`ffd.battle.action`, :func:`ffd.battle.vectors.replay_action`): every BTLACT
byte, MEMBER_STATUS, the target / resolved / alternate lists, the pending table,
BSC frames, sequence numbers, RNG draw count, and the *order* of every stubbed
call across all frames.

Sub-commands::

    python tools/action_oracle.py diff [--n 300] [--kind cmd]   # differential fuzz
    python tools/action_oracle.py export-vectors                # tests/fixtures/action_oracle_vectors.json

Environment: ``FFD_LIBJNIPROXY`` (or ``--so``).  Nothing from the binary is stored;
vectors contain only synthetic inputs and outputs.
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

import battle_oracle as BO  # noqa: E402
from arm_harness import HEAP, DEFAULT_SO  # noqa: E402
from ffd.battle import actor as A  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402
from ffd.battle import auto as AU  # noqa: E402
from ffd.battle.cint import s32  # noqa: E402
from ffd.battle.commands import Command  # noqa: E402

pick, rbits = BO.pick, BO.rbits

OBJ2 = HEAP + 0x300000          # per-actor MtxObjCtrl stand-ins, 0x200 bytes each
BAG = HEAP + 0x310000           # item count table (GameClass+0x25338 -> int[0x280])
BSCIMG = HEAP + 0x320000        # synthetic bsc.dat (banks 0 and 1, headers + code)
N_FRAMES_MAX = 600
MOVEPOS = '_ZN11BattleClass7MovePosER6BTLACTiiii'
ADDITEM = '_ZN9GameClass7AddItemEii'
SYSMSG = '_ZN9GameClass16GetSystemMessageEi'
#: Data reads below ``arm_harness.NULL_LIMIT`` that are a harness seam, not a fault: the
#: battle message table BattleClass+8 is not installed, so ChrActionAttack's counter-stance
#: message (the passive-counter branch and step 501) loads its string pointer through NULL
#: and hands it to the stubbed ``__strcpy_chk`` — presentation only.  (symbol, offset)
BENIGN_NULL_READS = (('_ZN11BattleClass15ChrActionAttackER6BTLACT', 0x130),
                     ('_ZN11BattleClass15ChrActionAttackER6BTLACT', 0x84c))


def null_faults(o):
    """The NULL-page accesses of the last run that are not a known harness seam: any
    write, or a read from an unlisted pc.  Non-empty = the original would SIGSEGV."""
    ok = {o.syms[n] + off for n, off in BENIGN_NULL_READS}
    return [h for h in o.null_hits if h[3] or h[0] not in ok]


def action_natives(o):
    """Mangled names of V.ACTION_NATIVE (BattleClass methods) + the base natives."""
    want = set(V.ACTION_NATIVE)
    extra = tuple(n for n in o.syms if n.startswith('_ZN11BattleClass') and BO.demangle(n) in want)
    return extra + ('_ZN9GameClass9QuickSortEPiii',)


# ------------------------------------------------------------------ state ---

def bsc_image(banks):
    """Synthetic bsc.dat: ``banks`` = [bank0, bank1], each {sid: (hooks4, code)}.
    Returns (image, {sid: off} bank 0, {sid: off} bank 1).  Hooks are relative to
    the hook word (as in the retail file); code starts at record + 8."""
    img = bytearray(0x10)
    offs = []
    for b, recs in enumerate(banks):
        sec = len(img)
        struct.pack_into('<i', img, 4 + 4 * b, sec)
        top = max(recs) + 1 if recs else 1
        table = bytearray(4 * top)
        body = bytearray()
        o = {}
        for sid in range(top):
            hooks, code = recs.get(sid, ((-1, -1, -1, -1), b'\x00'))
            rel = 4 * top + len(body)
            struct.pack_into('>I', table, 4 * sid, rel)
            o[sid] = sec + rel
            body += struct.pack('>4h', *hooks) + bytes(code)
        img += table + body
        offs.append(o)
    struct.pack_into('<i', img, 12, len(img))
    return bytes(img), offs[0], offs[1]


def hook_code(code_main, hook_codes):
    """Record code with hook bodies appended: returns (hooks4, code) where each
    hook value points at its body (relative to the hook word)."""
    code = bytearray(code_main)
    hooks = [-1, -1, -1, -1]
    for k, hc in hook_codes.items():
        hooks[k] = 8 + len(code) - 2 * k
        code += hc
    return tuple(hooks), bytes(code)


def rand_cmd_table(r):
    cmds = {}
    for cid in range(16):
        c = Command()
        c.b[0x26] = pick(r, 1, 1, 2, 2, 3, 4, 0xf, 0, 1)
        c.b[0x1c] = pick(r, 0x85, 0x88, 0, 2, 8, rbits(r, 8, 0.3))
        c.put(0x24, rbits(r, 16, 0.12) | pick(r, 0, 0, 1, 2, 0x40, 0x80), 'u16')
        c.put(0x18, pick(r, 0x18c0, 0x18c0, 0x10c0, 0, rbits(r, 16, 0.1)), 'u16')
        c.put(0x28, pick(r, 0, 0, 0, 0, 1, 2), 'u16')
        c.put(0x10, pick(r, 0, 100), 'i16')
        cmds[cid] = c
    cmds[1].b[0x26] = 1                 # Attack
    cmds[1].b[0x1c] = 0x85
    cmds[1].put(0x28, 0, 'u16')
    if r.random() < 0.7:                # may critical (retail Attack: flags bit12)
        cmds[1].put(0x24, cmds[1].get(0x24, 'u16') | 0x1000, 'u16')
    cmds[2].b[0x26] = 2                 # a spell / item command
    cmds[2].put(0x28, pick(r, 0, 0, 0, 1), 'u16')
    return cmds


def rand_spell(r, mid):
    m = BO.rand_magic(r)
    m.b[0:8] = bytes(8)                  # name pointer: none (no message text)
    m.put(0x34, pick(r, 0, 0, 0, 0, 0, 5, 6, 10, 12, 13), 'u16')
    m.put(0x36, pick(r, 0, 0, 0, 0, 0, 0, 1, 2), 'u16')
    m.put(0x42, rbits(r, 16, 0.1) | pick(r, 0, 1, 1, 0x200), 'u16')
    m.b[0x18] = pick(r, 1, 1, 2, 0, r.randint(0, 5))
    m.b[0x19] = pick(r, 0, r.randint(0, 40), 99)
    m.put(0x1e, pick(r, 100, 100, r.randint(-50, 300)), 'i16')
    m.put(0x4c, pick(r, 0, 0, 0, r.randint(1, 4)), 'u16')
    m.b[0x51] = r.randint(0, 5)
    m.b[0x44] = pick(r, 0, 2, 8, rbits(r, 8, 0.3))
    m.b[0x3e] = pick(r, 0, 1, 2, 2, 3)           # status mode (2 = removal: the Reflect mask path)
    m.put(0x40, pick(r, 0, rbits(r, 16, 0.2), 0x40, 0x80, 0xc0, r.randint(0, 0xffff)), 'u16')
    m.b[0x3d] = pick(r, 0, 0, 0, rbits(r, 8, 0.3))
    for k in range(0x52, 0x56):
        m.b[k] = pick(r, 0, 0, r.randint(0, 3))
    return m


def rand_item(r, iid):
    it = A.Item()
    it.type = r.randint(0, 30)
    it.put(0x1c, r.randint(1, 20), 'u16')
    it.put(0x22, r.randint(1, 20), 'u16')
    it.put(0x24, r.randint(1, 20), 'u16')
    it.put(0x26, rbits(r, 16, 0.15), 'u16')
    it.put(0x20, rbits(r, 16, 0.2), 'u16')
    it.b[0x1f] = pick(r, 0, 2, 8, rbits(r, 8, 0.3))
    it.put(0x1e, pick(r, 0, r.randint(0, 100)), 'u8')
    return it


def rand_idle_actor(r, bt, slot, present):
    side = 0 if slot < 5 else 1
    x = BO.rand_actor(r, side, slot, member_id=slot)
    x.present = int(present)
    x.status = (rbits(r, 16, 0.04) & ~0x2000) | pick(r, 0, 0, 0, 0, 0x80, 0x40, 0x400, 0x200)
    x.state = rbits(r, 32, 0.03) & ~0x80000000 | pick(r, 0, 0, 0, 0x20, 0x20000000, 0x800000, 0x10000000)
    x.result = rbits(r, 32, 0.02) & ~0x1ff8007 | pick(r, 0, 0, 0x800000, 0x1000000, 0x4000000)
    x.act = rbits(r, 32, 0.05) & ~0xf8000000 | pick(r, 0, 0, 0, 0x100)
    x.b[0x504] = 0
    x.b[0x506] = 0
    x.set32(0x608, -1)
    x.b[0x508:0x608] = bytes(0x100)
    x.b[0x610:0x618] = bytes(8)
    x.b[0x628] = pick(r, 0, 0, 0, 1)
    x.b[0x62c] = pick(r, 1, 1, 0)
    x.b[0x62d] = pick(r, 1, 1, 0)
    x.b[0x62e] = pick(r, 1, 1, 0)
    x.b[0x629] = pick(r, 0, 0, 1)
    x.b[0x62f] = pick(r, 0, 0, 0, 0, 1)
    x.b[0x15c] = pick(r, 0, 0, 1)
    x.set32(0x21c, pick(r, 0, 50, r.randint(0, 100)))
    x.set32(0x408, 0)
    x.set32(0x40c, 30000)
    for off in range(0x1b0, 0x1f8, 4):
        x.set32(off, 0)
    x.set32(0x238, pick(r, 0, 1, 2, 5))
    x.set32(0x23c, pick(r, 0, 1, 5))
    x.set32(0x13c, 100)
    x.speed_factor = 16
    x.set32(0x63c, r.randint(-40, 320))
    x.set32(0x640, r.randint(-20, 260))
    x.set32(0x18, pick(r, -1, r.randint(0, 5)) if side == 1 else -1)
    x.set32(0x1a4, pick(r, 0, 0, 1, 2, rbits(r, 10, 0.2)))
    x.set32(0xc4, pick(r, 0, 0, 0, rbits(r, 15, 0.15)))
    x.b[0x448:0x468] = bytes(0x20)
    x.b[0x4a0:0x4c0] = bytes(0x20)
    x.b[0x4e0:0x4f0] = bytes(0x10)
    x.b[0x618:0x620] = bytes(8)
    x.b[0x180:0x188] = bytes(8)
    x.b[0x188:0x190] = bytes(8)
    for i in range(8):
        x.set32(0x2b4 + 4 * i, pick(r, 1, r.randint(0, 15), -1) if i < 6 else -1)
    x.set32(0x2b4 + 4 * 6, -1)
    for off in (0x46c, 0x470):
        x.set32(off, r.randint(1, 20))
    x.set32(0x468, pick(r, 0, 1, 2))
    if x.member is not None:
        m = x.member
        m.set32(0x13c, pick(r, 0, 0, 30, r.randint(0, 100)))
        m.set32(0x140, pick(r, 0, 0, 50, r.randint(0, 100)))
        m.set32(0x190, pick(r, 0, 0, -50, r.randint(-120, 120)))
        m.set32(0x194, pick(r, 0, 0, r.randint(-120, 120)))
        m.set32(0x154, pick(r, 0, 0, r.randint(-20, 120)))
        m.b[0xbc] = pick(r, 0, 0, 2)
        m.put(0x4e, pick(r, 0, r.randint(1, 20)), 'i16')
        m.put(0x50, pick(r, 0, r.randint(1, 20)), 'i16')
    object.__setattr__(x, 'obj_visible', pick(r, 1, 1, 1, 0))
    object.__setattr__(x, 'obj_size', (20.0, 20.0))
    object.__setattr__(x, 'obj_box', (AU._f32(float(r.randint(0, 120))), AU._f32(float(r.randint(0, 120)))))
    object.__setattr__(x, 'obj_pos', [AU._f32(float(r.randint(-50, 400))) for _ in range(4)])
    object.__setattr__(x, 'hit_by', None)
    return x


def base_battle(r):
    bt = BO.rand_battle(r, nrand=240)
    bt.party_count = r.randint(1, 5)
    actors = {}
    for s in range(13):
        present = (s < bt.party_count and r.random() < 0.9) if s < 5 else r.random() < 0.6
        actors[s] = rand_idle_actor(r, bt, s, present)
    if not any(actors[s].present for s in range(5, 13)):
        actors[r.randint(5, 12)].present = 1
    if not any(actors[s].present for s in range(bt.party_count)):
        actors[0].present = 1
    pool = list(actors.values())
    for x in pool:
        if r.random() < 0.5:
            object.__setattr__(x, 'hit_by', r.choice(pool))
    bt.actors = actors
    bt.commands = rand_cmd_table(r)
    bt.magic = {mid: rand_spell(r, mid) for mid in range(1, 21)}
    bt.items = {iid: rand_item(r, iid) for iid in range(1, 21)}
    bt.bag = {iid: pick(r, 0, 1, 5) for iid in range(1, 21)}
    bt.phase = pick(r, 2, 2, 2, 2, 3)
    bt.control_flags = pick(r, 0, 0, 0, 0x400)
    bt.hooks_off, bt.formation_script = 1, 0
    bt.hook0_done = [1] * 13
    bt.pending = [-1] * 13
    bt.pending_count = 0
    bt.script_top = -1
    bt.frame_seq = [-1] * 32
    bt.seq = r.randint(0, 20)
    bt.targets, bt.alt_targets, bt.cur_targets = [], [], []
    bt.dmg_phase = bt.dmg_phase_hold = bt.apply_pending = bt.apply_flag = 0
    bt.script_hold = pick(r, 0, 0, 0, 1)
    bt.wait_count = 0
    bt.wait_time = 0
    bt.wait_flags = 0
    bt.msg_unit = pick(r, 0, 1, 5, r.randint(-10, 40))
    bt.enemy_count = sum(1 for s in range(5, 13) if actors[s].present and not actors[s].status & 0x80)
    bt.cmd_queue, bt.menu_queue = [None] * 13, [None] * 13
    bt.cmd_head = bt.cmd_tail = bt.menu_head = bt.menu_tail = 0
    bt.flags_7df0 &= ~0x30203
    bt.move_results = [pick(r, 0, 0, 1) for _ in range(r.randint(0, 40))]
    # bsc: monster scripts (bank 0: counter hook 1 and turn bodies), action scripts (bank 1)
    b0, b1 = {}, {}
    for sid in range(6):
        body = pick(r, b'\x00', b'\xff', act_code(r))
        hooks = {}
        if r.random() < 0.5:
            hooks[1] = pick(r, act_code(r), b'\xff', b'\x00')
        if r.random() < 0.3:
            hooks[3] = pick(r, act_code(r), b'\xff', b'\xff', b'\x00')
        b0[sid] = hook_code(body, hooks)
    for sid in range(4):
        b1[sid] = ((-1, -1, -1, -1), pick(r, b'\xff', b'\x00', act_code(r)))
    img, o0, o1 = bsc_image([b0, b1])
    bt.bsc_image, bt.bsc_offsets, bt.bsc_offsets1 = img, o0, o1
    bt.bsc_hooks = {sid: b0[sid][0] for sid in b0}
    return bt, actors


def act_code(r):
    """``ACTION typ id ; END_ACTION`` (sometimes END, or ACTION none)."""
    typ = pick(r, 0, 0, 1, 1, 2, 3)
    ident = r.randint(0, 15) if typ == 0 else r.randint(1, 20)
    return bytes([0x64, typ]) + struct.pack('>h', ident) + pick(r, b'\xff', b'\xff', b'\x00')


def start_record(bt, x, action, step=0):
    """As if SetStartAction(x, action) had just run."""
    i = r_free(bt)
    bt.pending[i] = x.party_slot
    bt.pending_count += 1
    bt.seq = s32(bt.seq + 1)
    x.set32(0x608, 0)
    x.b[0x508:0x528] = bytes(0x20)
    x.set32(0x508, action)
    x.set32(0x50c, bt.seq)
    x.set32(0x510, step)
    x.b[0x504] = 1


def r_free(bt):
    return bt.pending.index(-1)


ACTION_KINDS = ('cmd', 'cmd', 'magic', 'magic', 'auto', 'script', 'react', 'solo', 'backup', 'stance')
ESCAPE_KINDS = ('escape', 'escape', 'escape', 'phase5', 'init')


def scenario(r, kind=None):
    kind = kind or pick(r, *(ACTION_KINDS + ESCAPE_KINDS))
    if kind in ESCAPE_KINDS:
        return escape_scenario(r, kind)
    bt, actors = base_battle(r)
    party = [actors[s] for s in range(bt.party_count) if actors[s].present]
    mons = [actors[s] for s in range(5, 13) if actors[s].present]
    allp = [x for x in actors.values() if x.present]
    if kind == 'cmd':
        a = r.choice(party)
        a.status &= ~pick(r, 0x18c0, 0x18c0, 0)
        cid = pick(r, 1, 1, 1, r.randint(0, 15))
        if r.random() < 0.15:
            bt.commands[cid].b[0x26] = pick(r, 3, 4, 0xf, 0)
            bt.commands[cid].put(0x28, 0, 'u16')
        a.set32(0x418, cid)
        a.set32(0x41c, 0)
        a.set32(0x420, pick(r, 1, 1, 1, 2))
        for p in range(2):
            a.set32(0x434 + 4 * p, pick(r, 4, 4, 5, 6, 0, 1, 2, r.randint(0, 12)))
            a.set_ptr(0x448 + 8 * p, pick(r, None, r.choice(allp), r.choice(mons) if mons else None))
            a.set32(0x424 + 4 * p, pick(r, 0, r.randint(1, 20)))
        a.set32(0x468, pick(r, 0, 1, 1, 2, 3, 4))
        a.set32(0x474, pick(r, 1, r.randint(0, 15)))
        a.set32(0x4d0, pick(r, 0, 1, 2))
        if r.random() < 0.3:                             # backup allies
            for x in party:
                if x is not a:
                    x.set32(0xb8, x.state | 0x800000)
            bt.commands[cid].put(0x24, bt.commands[cid].get(0x24, 'u16') | 0x40, 'u16')
        start_record(bt, a, 10)
    elif kind == 'auto':
        a = r.choice(mons)
        a.status &= ~0xc0
        bt.play_action = pick(r, 1, 1, 2)
        a.set32(0x468, pick(r, 1, 2))
        a.set32(0x434, pick(r, 0, 2, 6, 4, 5, 1))
        a.set_ptr(0x448, pick(r, None, r.choice(allp)))
        a.set32(0x41c, 0)
        start_record(bt, a, 0x12)
    elif kind == 'script':
        a = r.choice(mons + party[:1])
        a.status &= ~0xc0
        sid = r.randint(0, 5)
        if a.side == 0:
            a.set32(0x18, sid)
        code = act_code(r)
        b0 = {s: (bt.bsc_hooks[s], _code_of(bt, 0, s)) for s in bt.bsc_offsets}
        b0[sid] = ((-1, -1, -1, -1), code)
        b1 = {s: ((-1, -1, -1, -1), _code_of(bt, 1, s)) for s in bt.bsc_offsets1}
        img, o0, o1 = bsc_image([b0, b1])
        bt.bsc_image, bt.bsc_offsets, bt.bsc_offsets1 = img, o0, o1
        bt.bsc_hooks = {s: b0[s][0] for s in b0}
        bt.seq = s32(bt.seq + 1)
        bt.script_top = 0
        bt.frame_seq[0] = bt.seq
        tm, ts = -1, -1
        if r.random() < 0.4:                             # a TARGET op ran before the ACTION
            tm = pick(r, 0, 2, 4, 5, 6, 1)
            ts = pick(r, -1, r.choice(allp).party_slot)
        bt.frames[0] = {'bank': 0, 'mode': 4, 'owner': a.party_slot, 'sel': a.party_slot,
                        'pc': o0[sid] + 8, 'op': 0xff, 'a1': a.party_slot, 'a2': a.party_slot,
                        'tmode': tm, 'tslot': ts}
    elif kind == 'magic':                               # a spell / item command (play action 2)
        a = r.choice(party)
        a.status &= ~pick(r, 0x18c0, 0x18c0, 0)
        a.status |= pick(r, 0, 0, 0, 0x8, 0x20)
        a.set32(0x418, 2)
        a.set32(0x41c, 0)
        a.set32(0x420, pick(r, 1, 1, 2))
        typ = pick(r, 1, 1, 1, 2, 2, 3, 4)
        a.set32(0x468, typ)
        a.set32(0x474, 2)
        a.set32(0x4d0, typ)
        for p in range(2):
            a.set32(0x424 + 4 * p, r.randint(1, 20))
            a.set32(0x434 + 4 * p, pick(r, 4, 5, 6, 0, 1, 2, 3, 7, r.randint(0, 12)))
            a.set_ptr(0x448 + 8 * p, pick(r, None, r.choice(allp)))
        a.set32(0x46c, a.i32(0x424))
        a.mp = pick(r, 0, 5, 999, r.randint(0, 100))
        for m in bt.magic.values():
            m.put(0x34, pick(r, 0, 0, 0, 0, 5, 6, 6, 10, 12, 13), 'u16')
            m.b[0x56] = pick(r, 0, 0, 1)
            m.b[0x57] = pick(r, 0, 0, 2)
        for x in allp:
            if r.random() < 0.3:
                x.set32(0xb8, x.state | 0x20)
        start_record(bt, a, 10)
    elif kind in ('backup', 'stance'):                  # an Attack with Backup allies / at a counter stance
        a = r.choice(party) if kind == 'backup' or r.random() < 0.5 else r.choice(mons)
        a.status &= ~0x1ec0
        a.state &= ~0x2
        t = r.choice([x for x in allp if x.side != a.side] or allp)
        t.status &= ~0xc0
        c = bt.commands[1]
        c.put(0x24, (c.get(0x24, 'u16') & ~0x7) | 0x40, 'u16')
        c.put(0x18, 0x18c0, 'u16')
        a.set32(0x41c, 0)
        a.set32(0x420, 1)
        a.set32(0x434, 4 if t.side == 1 else 0)
        a.set_ptr(0x448, t)
        if kind == 'backup':
            for x in party:
                if x is not a:
                    x.set32(0xb8, (x.state | 0x800000) & ~0x2)
                    x.status &= ~0x18c0
                    x.set32(0x41c, pick(r, 0, 0, 1, 2))   # the ally's pass index (+0x434/+0x448 slot)
                    x.set32(0x420, pick(r, 1, 2, 3))
            a.set32(0x41c, pick(r, 0, 0, 1))
            a.set32(0x420, max(2, a.i32(0x41c) + 1))
            a.set32(0x434 + 4 * a.i32(0x41c), 4 if t.side == 1 else 0)
            a.set_ptr(0x448 + 8 * a.i32(0x41c), t)
            a.set32(0x418, 1)
            start_record(bt, a, 10)
        else:
            t.or32(0xc0, 0x100)
            t.set32(0x21c, pick(r, 100, 0, 50, 99))
            if a.side == 0:
                a.set32(0x418, 1)
                start_record(bt, a, 10)
            else:
                bt.play_action = 1
                start_record(bt, a, 0x12)
    elif kind == 'solo':                                 # one of the other action records
        act = pick(r, 0x17, 0x18, 0x19, 0x1b, 0x1d, 0x16, 0x15, 0x10, 0x11, 0, 3, 4, 0xf, 0x20, 0x1a)
        a = r.choice(mons if act in (0x17, 0x19, 0x1b, 0x1d, 0x16, 0x15) or not party else allp)
        if act in (0x18, 0x19, 0x1b, 0x17):
            a.status |= 0x80
            a.hp = 0
            a.set32(0xbc, a.result | pick(r, 0, 0, 0x40000))
        if act == 0x16:
            a.status &= ~0x80
        if act == 0x1d:
            for x in mons:
                x.set32(0xbc, (x.result & ~0x4000000) | pick(r, 0, 0x4000000))
                if r.random() < 0.4 and x is not a:
                    x.status |= 0x80
            a.status &= ~0x80                            # a KO'd swapper never ends (retail: never)
        if act == 0x20:
            a.set32(0x46c, r.randint(1, 20))
        start_record(bt, a, act)
    else:                                                # react: counters etc. on the next pass
        for x in allp:
            if r.random() < 0.5:
                x.set32(0xbc, x.result | 0x800000)
                object.__setattr__(x, 'hit_by', r.choice(allp))
                x.set32(0x1a4, pick(r, 1, 1, 0, 3))
    decorate(r, bt, actors)
    if r.random() < 0.2:
        bt.dmg_phase = bt.dmg_phase_hold = 1
    return bt, actors, kind


def escape_scenario(r, kind):
    """Escape / battle-start states (driver ``escape``: CheckEscape → IsBtlWait →
    BattleScadule per frame with a scripted Escape-button input; driver ``init``:
    one InitBtlStatus call)."""
    if kind == 'init':
        bt, actors = base_battle(r)
        bt.start_flags = pick(r, 0, 0, 0, 0, 0, 0, 1, 2, 4, 8, 0x10, 0x40)
        bt.time_unit = pick(r, 60, 76, 90, 100, 112, 124, r.randint(-5, 400), 0)
        bt.party_count = pick(r, r.randint(1, 5), r.randint(1, 5), 0)
        plain = r.random() < 0.7                       # no boss-class monster: the roll happens
        for s, x in actors.items():
            x.set32(0x28, pick(r, r.randint(1, 99), r.randint(1, 99), r.randint(1, 99), 0, -3,
                               r.randint(100, 0x800000)))
            if s >= 5:
                x.set32(0xa4, 0 if plain else pick(r, 0, 0, 2, 4, 0x100))
            if x.member is not None:
                x.member.set32(0x158, pick(r, 0, 0, 0, 50, 100, r.randint(-5, 120)))
                x.member.set32(0x15c, pick(r, 0, 0, 0, 50, 100, r.randint(-5, 120)))
        if r.random() < 0.1:
            for s in range(5, 13):
                actors[s].present = 0
        if r.random() < 0.75 and len(bt.rng.raw) > 8:  # land on the preemptive / ambush boundaries
            bt.rng.raw[0] = pick(r, r.randint(0xd8, 0xff), 0xdf, 0xe0, 0xee, 0xef, 0xf0,
                                 0xe0 + r.randint(0, 0x1f)) + 0x100 * r.randint(0, 3)
            bt.rng.raw[1] = pick(r, r.randint(0, 0xbe), r.randint(0xbf, 0xff), 0xbe, 0xbf)
            for k in range(2, 8):
                bt.rng.raw[k] = pick(r, r.randint(0, 99), 0, 1, 49, 50, 99)
            for s2 in range(max(0, bt.party_count)):     # boundary values for the ambush-cancel roll
                m = actors[s2].member
                if m is not None and r.random() < 0.6:
                    m.set32(0x158, pick(r, 0, 1, 2, 50, 51, 100))
                    m.set32(0x15c, pick(r, 0, 1, 2, 50, 51, 100))
        bt.driver, bt.inputs = 'init', [0]
        return bt, actors, kind
    sub = pick(r, None, None, None, 'cmd', 'magic', 'react', 'solo', 'script')
    if sub is None:
        bt, actors = base_battle(r)
        decorate(r, bt, actors)
    else:
        bt, actors, _k = scenario(r, sub)
    party = [actors[s] for s in range(bt.party_count)]
    bt.phase = pick(r, 2, 2, 2, 2, 2, 3, 0)
    if kind == 'phase5':
        bt.phase, bt.phase_step = 5, pick(r, 0, 0, 1, 1, 2, 3)
    bt.time_unit = pick(r, 90, 60, 124, r.randint(1, 200))
    bt.escape_frames = pick(r, r.randint(0, 6), 1, 2, r.randint(7, 30), r.randint(-3, 0))
    bt.escape_count = pick(r, 0, 0, r.randint(0, 8), r.randint(-3, 40))
    bt.control_flags |= pick(r, 0, 0, 0, 1, 2, 3)
    bt.control_flags |= pick(r, 0, 0, 0x800)
    bt.start_flags |= pick(r, 0, 0, 0, 0x10, 0x10) | pick(r, 0, 0, 0x40)
    bt.enemy_turns = pick(r, 0, 0, 0, -2, 1, 1, 2, r.randint(-9, 3))
    bt.flags_7df0 |= pick(r, 0, 0, 0, 0, 0, 4)
    bt.cfg_active = pick(r, 0, 0, 0, 1)
    bt.menu_busy = pick(r, 0, 0, 0, 0, 1)
    bt.wait_mode = pick(r, 0, 1, 1)
    bt.menu_depth = pick(r, 0, 1, 1, 2, 2, 5)
    bt.bottom_msg = pick(r, 0, 0, 0, 0, 0, 1)
    bt.bottom_msg2 = pick(r, 0, 0, 1)
    bt.msg_on = pick(r, 0, 0, 0, 1)
    bt.msg_timer = pick(r, -1, 0, r.randint(1, 5))
    bt.formation_script = pick(r, 0, 0, 0, 1)
    bt.wait_flags = pick(r, 0, 0, 0, rbits(r, 11, 0.15) & 0x73f, 2, 4, 0x20, 0x100, 0x200, 0x400,
                         1, 0x11, 0x21, 0x101, 0x301)
    bt.wait_time = pick(r, 0, 0, r.randint(1, 4))
    bt.result_wait = pick(r, 0, 1, 1)
    bt.result_wait_mode = pick(r, 0, 1)
    bt.result_wait_timer = pick(r, 0, 3, -1)
    bt.screen_fx1 = pick(r, 0, 0, 0, 0x11, 0x10, 1, 0x22)
    bt.screen_fx2 = pick(r, 0, 0, 0, 0x11, 0x10, 1, 0x22, 0xf0)
    bt.bg_dirty = pick(r, 0, 0, 0, 0, 1)
    for x in party:
        if r.random() < 0.15:
            x.status |= pick(r, 0x40, 0x80, 0x200, 0x400, 0x800, 0x1000)
        if r.random() < 0.2:
            x.set32(0xb8, x.state | 0x20)        # Reflect
        if r.random() < 0.1:
            x.state |= pick(r, 2, 0x400, 0x20000)
        if x.obj_pos is not None and r.random() < 0.3:
            x.obj_pos[2] = AU._f32(pick(r, 680.0, 681.0, 679.0, 675.5, 691.9, 668.1, 700.0, 669.0, 692.0))
            if r.random() < 0.5:
                x.obj_pos[3] = AU._f32(float(int(x.obj_pos[1])))
    if r.random() < 0.1:                              # nobody can run
        for x in party:
            x.status |= 0x80
    if r.random() < 0.03:
        bt.party_count = 0
    n = pick(r, 5, 12, 30, r.randint(1, 60))
    pat, inputs = pick(r, 'hold', 'hold', 'tap', 'rand', 'release'), []
    if pat == 'hold':
        inputs = [0] * r.randint(0, 3) + [1] * n
    elif pat == 'tap':
        while len(inputs) < n:
            inputs += [1] * r.randint(1, 6) + [0] * r.randint(1, 3)
    elif pat == 'release':
        inputs = [1] * r.randint(1, 10) + [0] * r.randint(1, 4) + [1] * n
    else:
        inputs = [pick(r, 0, 1, 1) for _ in range(n)]
    bt.escape_held = inputs[0] if inputs else 0
    bt.driver, bt.inputs = 'escape', inputs
    return bt, actors, kind


def decorate(r, bt, actors):
    """Bias the battle towards the reactions and special paths: critical-HP party
    members and Cover-capable allies, Counter-capable members, counter stance,
    Reflect, Runic, low HP (deaths), boss classes, no-death bytes, dual wield."""
    party = [actors[s] for s in range(5)]
    for x in actors.values():
        if not x.present:
            continue
        if x.side == 0 and x.member is not None:
            if r.random() < 0.3:
                x.set32(0xb8, x.state | 0x20000000)
            if r.random() < 0.3:
                x.member.set32(0x140, pick(r, 100, 100, 50))
            if r.random() < 0.3:
                x.member.set32(0x13c, pick(r, 100, 100, 50))
        if r.random() < 0.15:
            x.or32(0xc0, 0x100)
            x.set32(0x21c, pick(r, 100, 0, 50))
        if r.random() < 0.2:
            x.set32(0xb8, x.state | 0x20)
        if r.random() < 0.05:
            x.set32(0xb8, x.state | 0x10000000)
        if r.random() < 0.3:
            x.hp = r.randint(1, 30)
        if x.side == 1:
            x.b[0xa4] = pick(r, 0, 0, 2, 4)
        x.status &= ~pick(r, 0, 0x1cc0, 0x1cc0)
    for m in bt.magic.values():
        if r.random() < 0.3:
            m.put(0x42, m.get(0x42, 'u16') | 1, 'u16')
        if r.random() < 0.25:                    # status-removal spell: the Reflect mask path
            m.b[0x3e] = 2
            m.put(0x40, m.get(0x40, 'u16') | pick(r, 0x40, 0x80, 0xc0), 'u16')
    for x in actors.values():                    # KO / Stone actors make the mask bits matter
        if x.present and r.random() < 0.25:
            x.status |= pick(r, 0x40, 0x80)
            if x.status & 0x80:
                x.hp = 0
    del party


def _code_of(bt, bank, sid):
    offs = bt.bsc_offsets if bank == 0 else bt.bsc_offsets1
    o = offs[sid]
    ends = sorted(v for v in list(bt.bsc_offsets.values()) + list(bt.bsc_offsets1.values()) if v > o)
    end = ends[0] if ends else len(bt.bsc_image)
    return bt.bsc_image[o + 8:end]


# ------------------------------------------------------------------ oracle ---

def install_action(o, bt, actors):
    offs, bt.bsc_offsets = bt.bsc_offsets, {}
    try:
        addr, used = BO.install(o, bt, actors)
    finally:
        bt.bsc_offsets = offs
    bc = o.BC
    for s, x in actors.items():
        ob = OBJ2 + s * 0x200
        o.write(ob, bytes(0x200))
        o.w8(ob + 0x8e, x.obj_visible & 0xff)
        o.write(ob + 0x64, struct.pack('<ff', *x.obj_size))
        o.write(ob + 0xb0, struct.pack('<ff', *x.obj_box))
        o.write(ob + 0x1c, struct.pack('<ff', x.obj_pos[0], x.obj_pos[1]))
        o.write(ob + 0x28, struct.pack('<ff', x.obj_pos[2], x.obj_pos[3]))
        o.w64(addr[s] + 0x648, ob)
        for off in (0x4e0, 0x4e8):
            v = x.ptr(bt, off)
            o.w64(addr[s] + off, o.actor(v.party_slot) if v is not None else 0)
    o.write(BAG, bytes(0x280 * 4))
    for iid, n in bt.bag.items():
        o.w32(BAG + 4 * iid, n)
    o.w64(o.GC + 0x25338, BAG)
    o.w32(o.GC + 0x4ddf0, bt.fusion_count)
    o.write(BSCIMG, bt.bsc_image + b'\0' * 64)
    o.retval['_ZN13BufferControl3GetEv'] = BSCIMG
    o.w64(bc + 0x81b8, BSCIMG)
    for i, f in enumerate(bt.frames):
        base = bc + 0x81cc + 0x2c * i
        if f is None:
            continue
        for off, key in ((0, 'bank'), (4, 'mode'), (0xc, 'owner'), (0x10, 'sel'), (0x14, 'pc'),
                         (0x18, 'op'), (0x1c, 'a1'), (0x20, 'a2'), (0x24, 'tmode'), (0x28, 'tslot')):
            o.w32(base + off, f[key])
    for i in range(13):
        x = bt.alt_targets[i] if i < len(bt.alt_targets) else None
        o.w64(bc + 0x7f80 + 8 * i, o.actor(x.party_slot) if x is not None else 0)
    for k, (off, size) in V.BCX2.items():
        v = getattr(bt, k) & 0xFFFFFFFF
        if size == 4:
            o.w32(bc + off, v)
        else:
            o.w8(bc + off, v)
    o.retval['memmove'] = _memmove(o)
    q = list(bt.move_results)
    pos = [0]

    def movepos(_args):
        v = q[pos[0]] if pos[0] < len(q) else 0
        pos[0] += 1
        return v
    o.retval[MOVEPOS] = movepos
    return addr, used, pos


def _memmove(o):
    def f(args):
        if args[2]:
            o.write(args[0], bytes(o.read(args[1], args[2])))
        return args[0]
    return f


def quiet_now(o):
    bc = o.BC
    if any(o.r32(bc + 0x8138 + 4 * i, signed=True) >= 0 for i in range(13)):
        return False
    if o.r32(bc + 0x81c0, signed=True) >= 0:
        return False
    return not o.read(bc + 0x7db0, 1)[0] and not o.read(bc + 0x7db4, 1)[0]


UI = HEAP + 0x330000            # BattleClass+0x6e40 UI object: +0xb0 -> buttons; [3] Escape, byte +0x12
TOUCH = HEAP + 0x331000         # GetTouchInfo() result (nothing touched)
ESC_BTN = UI + 0x300


def install_ui(o, held):
    o.write(UI, bytes(0x800))
    o.write(TOUCH, bytes(0x40))
    o.w64(o.BC + 0x6e40, UI)
    o.w64(UI + 0xb0, UI + 0x100)
    for i in range(4):
        o.w64(UI + 0x100 + 8 * i, UI + 0x200 + 0x40 * i if i != 3 else ESC_BTN)
    o.w8(ESC_BTN + 0x12, held)
    o.retval['_Z12GetTouchInfov'] = TOUCH


def run_escape_frames(o, inputs):
    """BattleMain's gameplay gate per frame: the input, CheckEscape → IsBtlWait →
    BattleScadule (a routine's 1 skips the rest of the frame)."""
    ce = o.syms['_ZN11BattleClass11CheckEscapeEv']
    wt = o.syms['_ZN11BattleClass9IsBtlWaitEv']
    sc = o.syms['_ZN11BattleClass13BattleScaduleEv']
    calls = []
    for held in inputs:
        o.w8(ESC_BTN + 0x12, held)
        for sym in (ce, wt, sc):
            ret = o.call(sym, o.BC, max_ins=20_000_000)
            calls += o.calls
            if sym != sc and ret & 1:
                break
    return len(inputs), calls


def run_frames(o, extra_passes):
    """BattleScadule until ``extra_passes`` frames after the battle went quiet
    (a reaction started in such a frame makes it busy again).  Returns (frames,
    stub calls of all frames)."""
    sym = o.syms['_ZN11BattleClass13BattleScaduleEv']
    calls = []
    n = q = 0
    while n < N_FRAMES_MAX:
        o.call(sym, o.BC, max_ins=20_000_000)
        calls += o.calls
        n += 1
        if quiet_now(o):
            q += 1
            if q > extra_passes:
                break
        else:
            q = 0
    return n, calls


def read_frames(o, top):
    out = []
    for i in range(max(0, top + 1)):
        base = o.BC + 0x81cc + 0x2c * i
        f = {key: o.r32(base + off, signed=True) for off, key in (
            (0, 'bank'), (4, 'mode'), (0xc, 'owner'), (0x10, 'sel'), (0x14, 'pc'), (0x18, 'op'),
            (0x1c, 'a1'), (0x20, 'a2'), (0x24, 'tmode'), (0x28, 'tslot'))}
        out.append(f)
    return out


def run_case(o, r, kind=None):
    bt, actors, kind = scenario(r, kind)
    state = V.encode_state(bt, actors)
    state['aux'] = V.encode_aux(bt, actors)
    driver = getattr(bt, 'driver', 'scadule')
    addr, used, mpos = install_action(o, bt, actors)
    o.enable_null_guard()
    o.null_hits.clear()
    saved = o.native
    o.native = saved + action_natives(o)
    try:
        if driver == 'escape':
            install_ui(o, bt.escape_held)
            n, calls = run_escape_frames(o, bt.inputs)
        elif driver == 'init':
            install_ui(o, 0)
            o.call(o.syms['_ZN11BattleClass13InitBtlStatusEv'], o.BC)
            n, calls = 1, list(o.calls)
        else:
            n, calls = run_frames(o, pick(r, 0, 1, 1, 2, 3))
    finally:
        o.native = saved
    arm_state = BO.readback(o, actors)
    exp_actors = {}
    for sl in actors:
        b0 = V.unruns(state['actors'][str(sl)]['b'], A.BTLACT_SIZE)
        b1 = bytearray(arm_state[sl][0])
        b1[0x4e0:0x4f0] = _handles(o, arm_state, sl, addr)
        m0 = state['actors'][str(sl)]['member']
        exp_actors[str(sl)] = {
            'b': V.changed(b0, b1),
            'member': V.changed(V.unruns(m0, A.MEMBER_SIZE), arm_state[sl][1]) if m0 is not None else None}
    cur, hit_by = BO.readback_lists(o, actors)
    bt0, ac0 = V.decode_state(state)
    V.apply_aux(bt0, ac0, state['aux'])
    ntg = o.r32(o.BC + 0x7f08, signed=True)
    tgts = [BO.slot_of(o, o.r64(o.BC + 0x7f10 + 8 * i)) for i in range(max(0, min(ntg, 13)))]
    alt = [BO.slot_of(o, o.r64(o.BC + 0x7f80 + 8 * i)) for i in range(13)]
    while alt and alt[-1] is None:
        alt.pop()
    extra_after = BO.read_extra(o, actors)
    extra_after['obj'] = {str(s): o.r8(OBJ2 + s * 0x200 + 0x8e) for s in actors}
    extra_after['obj_size'] = {str(s): list(struct.unpack('<ff', o.read(OBJ2 + s * 0x200 + 0x64, 8)))
                               for s in actors}
    extra_after['bsc_hooks'] = V._extra(bt0, ac0)['bsc_hooks']
    extra_after['bsc_offsets'] = V._extra(bt0, ac0)['bsc_offsets']
    top = o.r32(o.BC + 0x81c0, signed=True)
    hooks = [BO.demangle(nm) for nm, _a in calls if nm not in (BO.A_GETRAND, BO.ISBOTHHAND)]
    expect = {
        'n_frames': n, 'rand_used': len(used), 'hooks': hooks,
        'bc': [o.r32(o.BC + 0x7df0), o.r32(o.BC + 0x7db8), o.r32(o.BC + 0x6ce8)],
        'actors': exp_actors, 'cur_targets': cur, 'targets': tgts, 'hit_by': hit_by,
        'loot': [o.r32(o.BC + 0x7e10, signed=True), o.r32(o.BC + 0x7e14, signed=True)],
        'bcx': V._changed_dict(V._bcx(bt0), BO.read_bcx(o)),
        'queues': BO.read_queues(o) if BO.read_queues(o) != V._queues(bt0) else None,
        'extra': V._changed_dict(V._extra(bt0, ac0), extra_after),
        'aux': {'frames': read_frames(o, top),
                'obj_pos': {str(s): list(struct.unpack('<ff', o.read(OBJ2 + s * 0x200 + 0x1c, 8))
                                         + struct.unpack('<ff', o.read(OBJ2 + s * 0x200 + 0x28, 8)))
                            for s in actors},
                'alt': alt,
                'bcx2': {k: (o.r32(o.BC + off) if size == 4 else o.r8(o.BC + off))
                         for k, (off, size) in V.BCX2.items()},
                'moves_used': mpos[0],
                'escape_held': o.r8(ESC_BTN + 0x12) if driver in ('escape', 'init') else 0,
                'item_calls': [[s32(a[1]), s32(a[2])] for nm, a in calls if nm == ADDITEM],
                'messages': [s32(a[1]) for nm, a in calls if nm == SYSMSG]},
    }
    vec = {'case': 'action', 'kind': kind, 'state': state, 'expect': expect}
    if driver != 'scadule':
        vec['driver'], vec['inputs'] = driver, list(bt.inputs)
    faults = null_faults(o)
    if faults:
        # the original goes through a NULL pointer (a SIGSEGV on a device; Unicorn maps the
        # .so at 0, so the run "completes"): the model must refuse at the same point
        pc, ad, _sz, wr = faults[0]
        vec['fault'] = {'kind': 'null_deref', 'pc': pc, 'addr': ad, 'write': bool(wr), 'n': len(faults)}
        try:
            V.replay_action(vec)
        except A.OriginalNullDeref:
            return True, [], vec
        return False, [f'ARM went through NULL (pc {pc:#x}, addr {ad:#x}) but the model did not'], vec
    try:
        ok, probs = V.replay_action(vec)
    except A.OriginalNullDeref as e:
        return False, [f'model raised OriginalNullDeref ({e}) but the ARM run was clean'], vec
    return ok, probs, vec


def _handles(o, arm_state, sl, addr):
    data = bytes(o.read(addr[sl] + 0x4e0, 16))
    out = bytearray()
    for i in range(2):
        p = struct.unpack_from('<Q', data, 8 * i)[0]
        k = BO.slot_of(o, p)
        out += struct.pack('<Q', 0 if k is None else k + 1)
    return bytes(out)


# --------------------------------------------------------------------- cli ---

def _sha256(path):
    import hashlib
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=('diff', 'export-vectors'))
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    ap.add_argument('--n', type=int, default=200)
    ap.add_argument('--seed', type=int, default=20260923)
    ap.add_argument('--kind', default=None)
    ap.add_argument('--show', type=int, default=5)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                  'action_oracle_vectors.json'))
    args = ap.parse_args(argv)
    o = BO.BattleOracle(args.so)
    r = random.Random(args.seed)
    if args.cmd == 'diff':
        bad = shown = faults = 0
        kinds = {}
        for i in range(args.n):
            ok, probs, vec = run_case(o, r, args.kind)
            kinds.setdefault(vec['kind'], [0, 0])[0] += 1
            faults += bool(ok and vec.get('fault'))
            if not ok:
                bad += 1
                kinds[vec['kind']][1] += 1
                if shown < args.show:
                    shown += 1
                    print(f'case {i} ({vec["kind"]}, {vec["expect"]["n_frames"]} frames):')
                    for p in probs[:8]:
                        print('   ', p[:600])
        print(f'{args.n - bad}/{args.n} match', kinds)
        if faults:
            print(f'  {faults} of the matches are NULL dereferences in the original (model refused too)')
        return 1 if bad else 0
    vecs = []
    i = skipped = 0
    while len(vecs) < args.n:
        ok, probs, vec = run_case(o, r, args.kind)
        if not ok:
            raise SystemExit(f'model mismatch at case {i}: {probs[:3]}')
        i += 1
        if vec.get('fault'):                  # a crash is not a portable expectation
            skipped += 1
            continue
        vecs.append(vec)
    if skipped:
        print(f'skipped {skipped} NULL-dereference case(s)')
    with open(args.out, 'w') as fh:
        json.dump({'schema': 'fforacle.battle.action/1',
                   'about': 'Synthetic battle states run through the ORIGINAL FFD Android BattleScadule '
                            '(libjniproxy.so arm64 under Unicorn) frame by frame; no game data.',
                   'so_sha256': _sha256(args.so),
                   'seed': args.seed, 'vectors': vecs}, fh, separators=(',', ':'))
    print(f'wrote {len(vecs)} vectors to {args.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
