#!/usr/bin/env python3
"""event_oracle.py — whole-event runs of the ORIGINAL field event scheduler under emulation.

Family ``sched``: a synthetic map (map events + common events, each with a 0x40-byte header
and its commands), synthetic VM state, charas and GameClass lookups, then N field frames.
Each frame runs, natively in the user's own ``libjniproxy.so``:

1. ``FieldClass::UpdateMode`` when a mode change is pending (the SceneMain head);
2. the injected triggers of this frame (what MoveChara / MoveMessage / MoveFade / the pause
   modes produced after the previous frame's MoveEvent) are appended to the queue;
3. ``CheckRangeEvent`` → ``MoveEvent()`` → (queue snapshot) → ``MoveTrigger`` →
   ``MoveTimer`` — the event part of ``MoveMainProcess``;
4. ``ModeMain`` with ``MoveMainProcess`` / ``MovePlayer`` / ``MoveMessageSelect`` stubbed
   (the main-mode transitions).

Everything the scheduler calls runs natively: MoveEvent(int, bool), MoveEventScript,
MoveWait, UpdateWait, CheckStartEvent, CheckEventAppear, Push/PopEventInfo, the triggers,
EventIDToIndex, SetNextMode, MoveScript and the op handlers of the op families used (VM data,
ScriptIf, flow / wait / audio, MapChange, MovePlayer).  Stubbed and recorded: the chara
show / hide calls, SetFade / sound, SetCharaPosition, ModeChange, GetItemData,
SetTriggerKeyPush; stubbed as inputs: IsPlayerMoveEnd, KeyTrigger, the party lookups,
IsPaletteChange, IsPlayBGM, MoveMessageSelect.

The Python side is ``ffd/field/scheduler.py`` driving the verified op models
(``ffd/field/scheduler_ops.py``).  Compared after every frame: every record-stack slot
(7 words × 10), the stack counts, the wait records, the trigger queue after MoveEvent, the
FieldClass words 0x0..0xc (timer), 0xc18..0xc38 (modes), 0xc50..0xc68 (map change),
0xe460..0xf4a0 (variables, flags, triggers, frame, work area), the GameClass words, the
ordered hook calls, the print count and NULL accesses.  No game data: all synthetic.

    python tools/event_oracle.py diff [--n N] [--seed S]
    python tools/event_oracle.py export-vectors --seed 20261101 --n 300 \
           --out tests/fixtures/field_sched_vectors.json
    python tools/event_oracle.py retail [--maps 0,101,...]     # whole retail events
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import DEFAULT_SO, RET_SENTINEL, FRet  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
try:                                          # the model side runs without Unicorn
    from unicorn.arm64_const import UC_ARM64_REG_PC as UC_PC, UC_ARM64_REG_X1, UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X30  # noqa: E402
except ImportError:                           # pragma: no cover
    UC_PC = UC_ARM64_REG_X1 = UC_ARM64_REG_X5 = UC_ARM64_REG_X6 = UC_ARM64_REG_X30 = None
import field_oracle as FO  # noqa: E402
from ffd.field import vm_vars as VM  # noqa: E402
from ffd.field import scheduler as S  # noqa: E402
from ffd.field import scheduler_ops as SO  # noqa: E402

SCHEMA = 'fforacle.field.sched/1'
FN = '_ZN10FieldClass'
SCHED_NATIVE = tuple(FN + n for n in (
    '9MoveEventEv', '9MoveEventEib', '15MoveEventScriptEPi', '13MoveEventWaitEPi', '8MoveWaitEPiS0_',
    '10UpdateWaitEPi', '7SetWaitEPiii', '11GetWaitInfoEi', '15CheckStartEventEi',
    '21GetEventBootConditionEi', '12GetEventDataEi', '10GetEventIDEi', '10GetEventIDEPc',
    '19GetCommonEventCountEv', '13GetEventCountEv', '18GetTotalEventCountEv',
    '13PushEventInfoEiiiii', '13PushEventInfoEPi', '13PushEventInfoEiii', '13PushEventInfoEiiii',
    '12PopEventInfoEi', '12CheckTriggerEii', '10AddTriggerEii', '10AddTriggerEPi', '11MoveTriggerEv',
    '16CheckEventAppearEPc', '16CheckEventAppearEi', '22CheckEventAppearMemberEi',
    '15CheckRangeEventEv', '17UpdateEventAppearEv', '17UpdateEventAppearEib',
    '17GetCharaOfEventIDEi', '12IsCharaFlagsEPii', '20IsUpdateNextMainModeEv',
    '23IsUpdateNextSceneChangeEv', '11SetNextModeEii', '11SetNextModeEi', '19SetRegistryPositiveEPii',
    '14EventIDToIndexEi', '9MoveTimerEv', '24IsEventActorActionActiveEi', '15IsRootEventWaitEi',
    '10UpdateModeEv', '8ModeMainEv', '12SetMapChangeEiiiiiibb', '18SetMapChangeSelectEiiiii',
    '10MoveScriptEPcPi', '8ScriptIfEPcPi', '31ReadScriptVariableParamsOfShortEPciiPi')) + (
    '_Z13GetBuffToWordPci', '_Z13GetBuffToLongPci', '_ZN9GameClass8GetColorEiiii')
NATIVE = FO.NATIVE + SCHED_NATIVE
HOOKS = {FN + '12SetCharaHideEPi': 'FieldClass::SetCharaHide',
         FN + '14SetCharaAppearEPi': 'FieldClass::SetCharaAppear',
         FN + '16SetCharaPositionEPiiiii': 'FieldClass::SetCharaPosition',
         FN + '17SetTriggerKeyPushEv': 'FieldClass::SetTriggerKeyPush',
         '_ZN9GameClass11GetItemDataEi': 'GameClass::GetItemData',
         '_ZN9GameClass10ModeChangeEi': 'GameClass::ModeChange',
         '_ZN16PaletteCtrlClass15IsPaletteChangeEi': 'PaletteCtrlClass::IsPaletteChange',
         '_ZN14SoundCtrlClass9IsPlayBGMEv': 'SoundCtrlClass::IsPlayBGM',
         FN + '10MovePlayerEv': 'FieldClass::MovePlayer'}
HOOKS.update({k: v[0] for k, v in FO.FL_HOOKS.items() if 'EventIDToIndex' not in k})
HOOK_ARGS = {'FieldClass::SetCharaPosition': 4, 'GameClass::GetItemData': 1, 'GameClass::ModeChange': 1,
             'PaletteCtrlClass::IsPaletteChange': 1, 'FieldClass::SetFade': 4,
             'SoundCtrlClass::BGMFadeSet': 2, 'SoundCtrlClass::ReserveBGM': 2,
             'SoundCtrlClass::ReserveSE': 1, 'SoundCtrlClass::ReserveJINGLE': 1}
FC_RANGES = ((0x0, 0xc), (0xc18, 0xc38), (0xc50, 0xc68), (0xdc10, 0xdc14), (0xe460, 0xf4a0),
             (0xfc20, 0xfc24))
GC_WORDS = (VM.GC_FLAG5, VM.GC_BANK, VM.GC_LANG, SO.VO.APP_FLAGS, SO.VO.DUNGEON, SO.VO.DUNGEON + 4,
            SO.VO.DUNGEON + 8, SO.VO.DUNGEON + 12, 0x169c8)
FC_CONST_LEN = 0x140
MAX_INS = 2_000_000
BUDGET = 3000                      # model: commands per MoveEvent pass before calling it a runaway


# ================================================================== generator ====
def _s16b(v):
    return (v & 0xffff).to_bytes(2, 'big')


def _s32b(v):
    return (v & 0xffffffff).to_bytes(4, 'big')


def _appear(r, st):
    """A 31-byte appear block: most events have none, some one or two slots."""
    b = bytearray(31)
    if r.random() < 0.55:
        return bytes(b)
    for k in r.sample(range(6), r.choice((1, 1, 2))):
        off = (0, 5, 10, 19, 22, 25)[k]
        b[off] = 1
        if k in (0, 1):
            bank = r.choice((0, 0, 1, 2, 3, 4, 5, 7))
            b[off + 1] = bank
            b[off + 2:off + 4] = _s16b(r.randrange(40))
            b[off + 4] = r.choice((0, 1, 1, 2))
        elif k == 2:
            b[off + 1] = r.choice((0, 1, 2, 3, 4))
            b[off + 2:off + 4] = _s16b(r.randrange(6))
            b[off + 4:off + 8] = _s32b(r.choice((0, 1, 2, 5, -1)))
            b[off + 8] = r.choice((0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9))
        elif k == 3:
            b[off + 1:off + 3] = _s16b(r.choice([int(k) for k in st['items']] + [99]))
        elif k == 4:
            b[off + 1:off + 3] = _s16b(r.choice(st['party_ids'] + [0, 0, 7, 30, st['member_num']]))
        else:
            b[off + 1:off + 5] = _s32b(r.choice((0, 15, 30, 100)))
            b[off + 5] = r.randrange(7)
    return bytes(b)


def _ref(r, n_lines):
    """(target, p2, k, i) of a cheap reference."""
    t = r.choice((1, 2, 3, 3, 9, 9, 0xf))
    if t == 1:
        return t, 0, r.choice((0, 1, 2, 3, 4)), r.randrange(40)
    if t == 3:
        return t, 0, r.choice((0, 1, 2, 3, 4)), r.randrange(6)
    if t == 0xf:
        return t, 0, 0, r.choice((1, 2, 4))
    return t, 0, 0, r.choice((0, 1, 2, 3))


def _command(r, st, n_lines, ids):
    c = r.choice((0x03, 0x03, 0x04, 0x6b, 0x3d, 0x3d, 0x3f, 0x40, 0x57, 0x66, 0x66, 0x67, 0x32,
                  0x32, 0x2a, 0x2b, 0x34, 0x35, 0x36, 0x06, 0x41, 0x55))
    line = lambda: r.choice((0, 1, r.randrange(n_lines + 1), n_lines + 2))  # noqa: E731
    if c == 0x03:
        t, p2, k, i = _ref(r, n_lines)
        return bytes([3, t, 0]) + _s16b(r.choice((0, 1, 2, 3, 4))) + _s16b(r.randrange(6)) + \
            _s16b(r.choice((0, 0, 1, 2, 5))) + _s16b(p2) + _s16b(k) + _s32b(i)
    if c == 0x04:
        return bytes([4, 0]) + _s16b(r.choice((0, 1, 2, 3, 4))) + _s16b(r.randrange(40)) + \
            _s16b(r.choice((0, 1, 2)))
    if c == 0x6b:
        n = r.randint(1, 3)
        return bytes([0x6b, r.choice((0, 1, 2, 3)), n]) + b''.join(
            _s16b(r.randrange(6)) + _s32b(r.choice((0, 1, 2, 7))) for _ in range(n))
    if c == 0x3d:
        lt, lp2, lk, li = _ref(r, n_lines)
        rt, rp2, rk, ri = 9, 0, 0, r.choice((0, 1, 2))
        return bytes([0x3d, 0, 0, lt]) + _s16b(lp2) + _s16b(lk) + _s32b(li) + bytes([0, rt]) + \
            _s16b(rp2) + _s16b(rk) + _s32b(ri) + _s16b(r.choice((0, 0, 1, 2, 3, 4, 5))) + _s16b(line())
    if c == 0x3f:
        return bytes([0x3f]) + _s16b(line())
    if c == 0x40:
        n = r.randint(1, 3)
        return bytes([0x40, n]) + b''.join(_s16b(line()) for _ in range(n))
    if c == 0x57:
        return bytes([0x57])
    if c == 0x66:
        ev = r.choice(ids)
        return bytes([0x66, 0, 0]) + _s16b(ev) + _s16b(r.choice((0, 0, 1, 2)))
    if c == 0x67:
        v = r.choice((0, 1, 2, 3)) << 24 | r.randrange(6) << 8 | r.choice((0x10, 0x20, 0x30, 0xff, 0))
        return bytes([0x67]) + _s32b(v)
    if c == 0x32:
        return bytes([0x32]) + _s16b(r.choice((0, 1, 2, 3, -1, 5)))
    if c == 0x2a:
        return bytes([0x2a, r.randrange(2), r.randrange(4), 0, 0, 0, 255]) + _s16b(r.choice((4, 8))) + \
            bytes([r.choice((0, 1, 1))])
    if c == 0x2b:
        return bytes([0x2b, 1, 2, 3, r.choice((1, 2))])
    if c == 0x34:
        return bytes([0x34, 0, r.choice((0, 1)), 0]) + bytes([r.choice((0, 1, 2, 3))])
    if c in (0x35, 0x36):
        return bytes([c, 0]) + _s16b(r.choice((1, 5, 20, 120)))
    if c == 0x06:
        return bytes([6, r.choice((0, 0, 1, 2)), r.choice((0, 1)), r.choice((0, 1)), 0]) + _s16b(0) + \
            _s16b(r.choice((0, 1, 2)))
    if c == 0x41:
        return bytes([0x41, 0]) + b''.join(_s16b(v) for v in (r.randrange(5), 0, 3, 4, 1))
    return bytes([0x55, 0]) + b''.join(_s16b(v) for v in (r.randrange(5), 0, 3, 4, 1))


def gen(r):
    st = {'family': 'sched', 'party_ids': [r.randrange(1, 12) if r.random() < 0.7 else r.randrange(12) for _ in range(5)],
          'control_pos': r.randrange(5), 'member_num': r.randint(1, 5),
          'items': {str(i): [r.choice((-1, 0, 1)), r.choice((0, 1, 3))] for i in r.sample(range(40), 4)}}
    n_map, n_com = r.randint(1, 6), r.randint(0, 4)
    ids = r.sample(range(1, 60), n_map) + [0x100 + k for k in range(n_com)]
    if n_map > 1 and r.random() < 0.1:
        ids[1] = ids[0]                                  # two events share an id
    evs, charas = [], []
    for j, eid in enumerate(ids):
        h = bytearray(0x40)
        h[0:2] = _s16b(eid)
        h[2], h[3], h[4], h[5] = r.randrange(4), r.randrange(4), r.randint(1, 2), r.randint(1, 2)
        h[7] = r.choice((0, 1, 1)) if j < n_map else 1
        h[8] = r.choice((0, 0, 1, 2, 3, 4, 4, 5, 5, 6, 7, 8))
        h[9:40] = _appear(r, st)
        h[0x2e] = r.choice((0, 0, 1))
        n_lines = r.randint(1, 8)
        scripts = [_command(r, st, n_lines, ids) for _ in range(n_lines)]
        evs.append({'header': h.hex(), 'scripts': [s.hex() for s in scripts]})
        if h[7] == 0:
            charas.append([eid, r.choice((0, 0x4000, 0x4800, 0x800, 0xc000)), r.choice((eid, 0)),
                           r.choice((0, 4))])
    st['n_map'], st['events'], st['charas'] = n_map, evs, charas
    st['fc'] = {}
    for bank, (base, stride) in VM.VAR_BASE.items():
        for k in range(6):
            st['fc'][hex(base + k * 4)] = r.choice((0, 0, 1, 2, 5, -1))
    for bank, (base, stride) in VM.FLAG_BASE.items():
        st['fc'][hex(base)] = r.getrandbits(32)
        st['fc'][hex(base + 4)] = r.getrandbits(8)
    st['fc'][hex(VM.PAGE_REG)] = 0
    for k in range(8):
        st['fc'][hex(S.SELECT_RESULTS + 8 * k)] = r.randrange(n_map + 3)
    st['fc'][hex(S.OBSERVE)] = r.getrandbits(6)
    st['fc'][hex(S.MODE)] = st['fc'][hex(S.NEXT_MODE)] = 0x20000
    st['fc'][hex(S.MODE_PARAM)] = r.randrange(n_map + n_com)
    st['fc0'] = bytes([r.choice((0, 2, 3, 7, 0xb)), 0, 0, 0]).hex() + _s32b(r.choice((0, 14, 16)))[::-1].hex() + \
        _s32b(r.choice((0, 13)))[::-1].hex()
    st['dc35'] = int(r.random() < 0.08)
    st['gc'] = {hex(VM.GC_FLAG5): r.getrandbits(32)}
    st['timer_max'] = r.choice((20, 100000))
    st['rand'] = [r.getrandbits(31) for _ in range(40)]
    st['pre'] = []                                        # records already running
    for _ in range(r.choice((0, 0, 1, 2))):
        i = r.randrange(n_map + n_com)
        st['pre'].append([i, r.choice((0, 0, 3)), r.choice((0, 1)), i, r.randrange(3),
                          r.choice((0, 1, 3, 0xb)), r.choice((0, 1, 2))])
    trig_pool = lambda: r.choice([(1, r.randrange(n_map + n_com)), (2, r.choice((0x10, 0x20, 1, 0x31, 0x100, 0xff))),  # noqa: E731
                                  (2, r.getrandbits(9)),
                                  (4, 0), (7, r.randrange(4)), (0xc, 0), (0xd, 0), (0xe, 0),
                                  (0x1e, r.choice(ids)), (0x19, r.choice(ids)), (0x1a, r.choice(ids)),
                                  (0x1f, 0), (8, 0)])
    st['frames'] = []
    for _ in range(r.randint(2, 8)):
        st['frames'].append({'inject': [list(trig_pool()) for _ in range(r.choice((0, 0, 1, 2, 3)))],
                             'player': [r.choice((0, 0, 1)), r.randrange(5), r.randrange(5)],
                             'move_end': r.random() < 0.5, 'key_select': r.random() < 0.3,
                             'palette_busy': r.random() < 0.3, 'bgm_playing': r.random() < 0.3,
                             'message_select': r.random() < 0.3})
    return st


# ================================================================== ARM side ====
class EventOracle(FO.FieldOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.native = NATIVE


def _install(o, st):
    o.setup()
    F, A = o.F, o.A
    o.write(F, bytes.fromhex(st['fc0']))
    for k, v in st['fc'].items():
        o.w32(F + int(k, 16), v)
    o.w8(F + S.START_DISABLED, st['dc35'])
    for k, v in st['gc'].items():
        o.w32(A + int(k, 16), v)
    const = bytearray(FC_CONST_LEN)
    const[S.TIMER_MAX:S.TIMER_MAX + 4] = _s32b(st['timer_max'])
    if st.get('family') == 'retail' and st.get('const'):
        const = bytearray.fromhex(st['const'])
    ca = o.alloc(FC_CONST_LEN); o.write(ca, const)
    o.w64(F + 0xfbc0, ca); o.w64(A + 0x44c90, ca)
    evs = st['events']
    n = len(evs)
    o.w32(F + 0xf3d8, st['n_map']); o.w32(F + 0xf3f8, n - st['n_map'])
    hdr_tab, scr_tab, cnt_tab = o.alloc(8 * n), o.alloc(8 * n), o.alloc(4 * n)
    wait_tab, stk_tab, stk_cnt = o.alloc(8 * n), o.alloc(8 * n), o.alloc(4 * n)
    o.stacks = []
    o.waits = []
    for i, e in enumerate(evs):
        h = o.alloc(0x40); o.write(h, bytes.fromhex(e['header'])); o.w64(hdr_tab + 8 * i, h)
        ptrs = o.alloc(8 * max(1, len(e['scripts'])))
        for j, s in enumerate(e['scripts']):
            b = bytes.fromhex(s)
            a = o.alloc(len(b) + 16); o.write(a, b); o.w64(ptrs + 8 * j, a)
        o.w64(scr_tab + 8 * i, ptrs); o.w32(cnt_tab + 4 * i, len(e['scripts']))
        wi = o.alloc(12); o.w32(wi, i); o.w64(wait_tab + 8 * i, wi); o.waits.append(wi)
        slots = o.alloc(8 * S.STACK_DEPTH)
        recs = []
        for k in range(S.STACK_DEPTH):
            rp = o.alloc(0x1c); o.w64(slots + 8 * k, rp); recs.append(rp)
        o.w64(stk_tab + 8 * i, slots); o.stacks.append(recs)
    o.w64(F + 0xf3e0, hdr_tab); o.w64(F + 0xf3f0, scr_tab); o.w64(F + 0xf3e8, cnt_tab)
    o.w64(F + 0xf3d0, wait_tab); o.w64(F + 0xf418, stk_tab); o.w64(F + 0xf420, stk_cnt)
    o.stk_cnt = stk_cnt
    for rec in st['pre']:                                   # [root, state, par, ev, line, wkind, wval]
        root = rec[0]
        c = o.r32(stk_cnt + 4 * root)
        if c < S.STACK_DEPTH:
            rp = o.stacks[root][c]
            for k, v in enumerate([1, root, int(st['n_map'] <= rec[3]), rec[1], rec[2], rec[3], rec[4]]):
                o.w32(rp + 4 * k, v)
            o.w32(stk_cnt + 4 * root, c + 1)
            if rec[1] == 3:
                o.w32(o.waits[root] + 4, rec[5]); o.w32(o.waits[root] + 8, rec[6])
    for k, c in enumerate(st['charas']):
        if isinstance(c, dict):
            continue                                        # family evref writes them itself
        eid, flags, act, ast = c
        a = F + S.CHARAS + k * S.CHARA_SIZE
        o.w32(a + S.CH_ID, eid); o.w32(a + S.CH_FLAGS, flags)
        o.w32(a + S.CH_ACTION, act); o.w32(a + S.CH_ACTION_STATE, ast)
    for k in range(len(st['charas']), S.N_CHARAS):
        o.w32(F + S.CHARAS + k * S.CHARA_SIZE, -1)
    pl = o.alloc(0x100); o.w64(F + 0x9a68, pl); o.player = pl
    ic, ifl = o.alloc(4 * 128), o.alloc(4 * 128)
    for i in range(128):
        o.w32(ifl + 4 * i, -1)
    for k, (fl, cnt) in st['items'].items():
        o.w32(ifl + 4 * int(k), fl); o.w32(ic + 4 * int(k), cnt)
    o.w64(A + 0x25340, ifl); o.w64(A + 0x25338, ic)
    s32 = o.s32
    o.retval['_ZN9GameClass16GetPartyMemberIDEi'] = \
        lambda a: st['party_ids'][s32(a[1])] if 0 <= s32(a[1]) < 5 else -1
    o.retval['_ZN9GameClass19GetControlMemberPosEv'] = st['control_pos']
    o.retval['_ZN9GameClass12GetMemberNumEv'] = st['member_num']
    o.rand_sequence(st['rand'])


def _trim(slots):
    """Record slots up to the last one that holds anything (the rest are all zero)."""
    out = []
    for stack in slots:
        k = len(stack)
        while k and not any(stack[k - 1]):
            k -= 1
        out.append(stack[:k])
    return out


def _snapshot(o, st, trig):
    F = o.F
    n = len(st['events'])
    fc = {}
    for lo, hi in FC_RANGES:
        for off in range(lo, hi, 4):
            v = o.r32(F + off)
            if v:
                fc[hex(off)] = v
    for off in (0xf3d0, 0xf3e0, 0xf3e8, 0xf3f0, 0xf418, 0xf420, 0xf400, 0xf408, 0xf410):
        fc.pop(hex(off), None); fc.pop(hex(off + 4), None)
    return {'counts': [o.r32(o.stk_cnt + 4 * i) for i in range(n)],
            'slots': _trim([[[o.r32(rp + 4 * k, True) for k in range(7)] for rp in o.stacks[i]] for i in range(n)]),
            'waits': [[o.r32(o.waits[i] + 4 * k, True) for k in range(3)] for i in range(n)],
            'trig': trig, 'fc': fc,
            'gc': {hex(k): o.r32(o.A + k) for k in GC_WORDS}}


def _hooks(o, extra=None):
    out = []
    for name, a in o.calls:
        if extra and name in extra:
            label, k = extra[name]
            out.append([label] + [o.s32(x) for x in a[1:1 + k]])
        elif name in HOOKS:
            label = HOOKS[name]
            if label in ('FieldClass::SetCharaHide', 'FieldClass::SetCharaAppear'):
                out.append([label, o.r32(a[1], True)])
                continue
            k = HOOK_ARGS.get(label, 0)
            args = [o.s32(x) for x in a[1:1 + k]]
            if label == 'FieldClass::SetCharaPosition':
                args = [o.s32(x) for x in a[2:5]]         # layer, x, y (dir: x5, not captured)
            if label == 'SoundCtrlClass::ReserveBGM':
                args[1] &= 1
            if label == 'FieldClass::SetFade':
                args[2] &= 0xFFFFFFFF
            out.append([label] + args)
    return out


def arm(o, st):
    _install(o, st)
    F = o.F
    frames, hooks, prints, rands = [], [], 0, 0

    def run(sym):
        nonlocal prints, rands
        o.call(sym, F, max_ins=MAX_INS)
        if o.uc.reg_read(UC_PC) != RET_SENTINEL:
            raise S.Runaway(sym)
        hooks.extend(_hooks(o))
        prints += sum(1 for n, _ in o.calls if '_sprintf' in n)
        rands += sum(1 for n, _ in o.calls if n == '_Z7GetRandv')
    for fr in st['frames']:
        o.retval[FN + '15IsPlayerMoveEndEv'] = int(fr['move_end'])
        o.retval['_ZN9GameClass10KeyTriggerEi'] = int(fr['key_select'])
        o.retval['_ZN16PaletteCtrlClass15IsPaletteChangeEi'] = int(fr['palette_busy'])
        o.retval['_ZN14SoundCtrlClass9IsPlayBGMEv'] = int(fr['bgm_playing'])
        o.retval[FN + '17MoveMessageSelectEv'] = int(fr['message_select'])
        layer, x, y = fr['player']
        o.w32(o.player + 8, layer); o.w32(o.player + 0xc, x); o.w32(o.player + 0x10, y)
        if o.r32(F + S.NEXT_MODE) >> 16 != 2:
            frames.append({'stop': o.r32(F + S.NEXT_MODE)})
            break
        if o.r32(F + S.MODE) != o.r32(F + S.NEXT_MODE):
            run(FN + '10UpdateModeEv')
        for t, p in fr['inject']:
            o.call(FN + '10AddTriggerEii', F, t, p)
        run(FN + '15CheckRangeEventEv')
        run(FN + '9MoveEventEv')
        n = o.r32(F + S.TRIG_COUNT)
        trig = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(n)]
        run(FN + '11MoveTriggerEv')
        run(FN + '9MoveTimerEv')
        run(FN + '8ModeMainEv')
        frames.append(_snapshot(o, st, trig))
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits),
            'rand_used': rands}


# ================================================================== model side ====
def _events(st):
    return [S.Event(bytes.fromhex(e['header']), [bytes.fromhex(s) for s in e['scripts']]) for e in st['events']]


def build(st, run_op=None):
    """Scheduler + op runner for a vector state."""
    m = VM.FieldMem()
    m.fc[0:12] = bytes.fromhex(st['fc0'])
    for k, v in st['fc'].items():
        m.w32(int(k, 16), v)
    m.fc[S.START_DISABLED] = st['dc35']
    m.w32(0xf3d8, st['n_map']); m.w32(0xf3f8, len(st['events']) - st['n_map'])
    m.gc = {int(k, 16): v & 0xFFFFFFFF for k, v in st['gc'].items()}
    world = S.World(party_ids=st['party_ids'], control_pos=st['control_pos'], member_num=st['member_num'],
                    items=st['items'], timer_max=st['timer_max'])
    seq, used = list(st['rand']), [0]

    def rand(n):
        n = VM._s32(n)
        if n == 0:
            return 0
        x = seq[used[0]] & 0x7fffffff if used[0] < len(seq) else 0
        used[0] += 1
        return x - VM._cdiv(x, n) * n
    gcw = m.gc

    def op_runner(sched, op, frame):
        SO.run_op(sched, op, frame, gcw, rand=rand)
    sched = S.Scheduler(m, _events(st), st['n_map'], run_op or op_runner, world)
    sched.budget = BUDGET
    for rec in st['pre']:
        root = rec[0]
        c = sched.counts[root]
        if c < S.STACK_DEPTH:
            sched.slots[root][c][:] = [1, root, int(st['n_map'] <= rec[3]), rec[1], rec[2], rec[3], rec[4]]
            sched.counts[root] = c + 1
            if rec[1] == 3:
                sched.waits[root][1], sched.waits[root][2] = rec[5], rec[6]
    for k, c in enumerate(st['charas']):
        if isinstance(c, dict):
            continue
        eid, flags, act, ast = c
        a = S.CHARAS + k * S.CHARA_SIZE
        m.w32(a + S.CH_ID, eid); m.w32(a + S.CH_FLAGS, flags)
        m.w32(a + S.CH_ACTION, act); m.w32(a + S.CH_ACTION_STATE, ast)
    for k in range(len(st['charas']), S.N_CHARAS):
        m.w32(S.CHARAS + k * S.CHARA_SIZE, -1)
    return sched, used


def _msnap(sched, trig):
    m = sched.m
    fc = {}
    for lo, hi in FC_RANGES:
        for off in range(lo, hi, 4):
            v = m.r32(off)
            if v:
                fc[hex(off)] = v
    for t, p in []:
        pass
    return {'counts': list(sched.counts), 'slots': _trim([[list(r) for r in s] for s in sched.slots]),
            'waits': [list(w) for w in sched.waits], 'trig': trig, 'fc': fc,
            'gc': {hex(k): m.gc.get(k, 0) & 0xFFFFFFFF for k in GC_WORDS}}


def _sync_trig_mem(sched):
    """The queue lives in FieldClass memory in the original: mirror count + entries."""
    m = sched.m
    m.w32(S.TRIG_COUNT, len(sched.triggers))
    for k, (t, p) in enumerate(sched.triggers):
        m.w32(S.TRIG_BASE + 8 * k, t); m.w32(S.TRIG_BASE + 8 * k + 4, p)


def model(st):
    sched, used = build(st)
    m = sched.m
    frames = []
    for fr in st['frames']:
        w = sched.world
        w.player = tuple(fr['player']); w.player_move_end = fr['move_end']; w.key_select = fr['key_select']
        w.palette_busy = fr['palette_busy']; w.bgm_playing = fr['bgm_playing']
        w.message_select = fr['message_select']
        if m.r32(S.NEXT_MODE) >> 16 != 2:
            frames.append({'stop': m.r32(S.NEXT_MODE)})
            break
        if m.r32(S.MODE) != m.r32(S.NEXT_MODE):
            update_mode(sched)
        for t, p in fr['inject']:
            sched.add_trigger(t, p)
        sched.check_range_event()
        sched.move_events()
        trig = [list(x) for x in sched.triggers]
        _sync_trig_mem(sched)
        sched.clear_triggers()
        m.w32(S.TRIG_COUNT, 0)
        sched.move_timer()
        mode_main(sched)
        frames.append(_msnap(sched, trig))
    return {'frames': frames, 'hooks': [list(h) for h in sched.hooks], 'prints': m.prints, 'null': 0,
            'rand_used': used[0]}


def update_mode(sched):
    """FieldClass::UpdateMode (the parts a main-family change touches)."""
    m = sched.m
    old, new = m.r32(S.MODE), m.r32(S.NEXT_MODE)
    m.prints += 2
    m.w32(S.MODE_COUNT, 0)
    m.w32(S.PREV_MODE, old)
    m.w32(S.MODE, new)
    m.w32(S.MODE_PARAM, m.r32(S.NEXT_PARAM))
    if (new ^ old) > 0xffff:
        fam = ((new - 0x10000) & 0xFFFFFFFF) >> 16
        m.w32(0xc38, 0); m.w32(0xc3c, 0)
        if fam == 3:
            pass                                   # FC+0xfba8 (8 bytes) = 0: outside the compared ranges
        elif fam == 2:
            VM.set_variable(m, 0, 0, new & 0xffff)  # field_constant byte 0x28 (synthetic 0)
        elif fam == 0:
            raise NotImplementedError('UpdateMode to init: InitInit')
        if new >> 16 == 1:
            m.w32(0xc30, 0); m.w32(0xc34, 0)


def mode_main(sched):
    """FieldClass::ModeMain after MoveMainProcess."""
    m = sched.m
    c = m.r32(S.MODE)
    nxt = None
    if c == 0x21000:
        nxt = 0x100000
    elif c == 0x20101:
        if not sched.world.message_select:
            nxt = 0x20000
    elif c == 0x20000:
        sched.hooks.append(('FieldClass::MovePlayer',))
    elif (m.r32(S.NEXT_MODE) ^ c) >> 16 == 0:
        if not sched.is_root_wait(VM._s32(m.r32(S.MODE_PARAM))):
            nxt = 0x20000
    if nxt is not None:
        m.prints += 3
        m.w32(S.NEXT_MODE, nxt)
        m.w32(S.NEXT_PARAM, 0)
    m.w32(0xc34, m.r32(0xc34) + 1)


# ================================================================== driver ====
def _diff(a, b, path=''):
    if type(a) != type(b):
        return [f'{path}: {a!r} != {b!r}']
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f'{path}.{k}: {a.get(k)!r} != {b.get(k)!r}')
            else:
                out += _diff(a[k], b[k], f'{path}.{k}')
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f'{path}: len {len(a)} != {len(b)}: {a!r} vs {b!r}'[:400]]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += _diff(x, y, f'{path}[{i}]')
        return out
    return [] if a == b else [f'{path}: {a!r} != {b!r}']


def compare(o, st, fam=None):
    _gen, _arm, _model = fam or (gen, arm, model)
    try:
        e = _arm(o, st)
    except S.Runaway:
        return None, None, None
    try:
        g = _model(st)
    except Exception as ex:  # noqa: BLE001
        return e, None, [f'model raised {type(ex).__name__}: {ex}']
    return e, g, _diff(e, g)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff'); d.add_argument('--n', type=int, default=200); d.add_argument('--seed', type=int, default=1)
    d.add_argument('--show', type=int, default=3)
    x = sub.add_parser('export-vectors'); x.add_argument('--n', type=int, default=300)
    x.add_argument('--seed', type=int, default=20261101); x.add_argument('--out', required=True)
    for q in (d, x):
        q.add_argument('--family', default='sched', choices=('sched', 'evref', 'reload', 'mapinfo', 'select', 'scene', 'end', 'calls', 'frame', 'ftouch', 'hits', 'screen', 'producers', 'message', 'sentence'))
    a = ap.parse_args(argv)
    fam = {'sched': (gen, arm, model), 'evref': (gen_ref, arm_ref, model_ref),
           'reload': (gen_reload, arm_reload, model_reload),
           'mapinfo': (gen_mapinfo, arm_mapinfo, model_mapinfo),
           'select': (gen_select, arm_select, model_select),
           'scene': (gen_scene, arm_scene, model_scene),
           'end': (gen_end, arm_end, model_end),
           'calls': (gen_calls, arm_calls, model_calls),
           'frame': (gen_frame, arm_frame, model_frame),
           'ftouch': (gen_ftouch, arm_frame, model_frame),
           'hits': (gen_hits, arm_hits, model_hits),
           'screen': (gen_screen, arm_screen, model_screen),
           'producers': (gen_producers, arm_producers, model_producers),
           'message': (gen_message, arm_message, model_message),
           'sentence': (gen_sentence, arm_sentence, model_sentence)}[a.family]
    o = EventOracle()
    r = random.Random(a.seed)
    if a.cmd == 'diff':
        bad = skipped = 0
        for i in range(a.n):
            st = fam[0](r)
            e, g, d_ = compare(o, st, fam)
            if d_ is None:
                skipped += 1
                continue
            if d_:
                bad += 1
                if bad <= a.show:
                    print(f'case {i}: {len(d_)} differences'); print('  ' + '\n  '.join(d_[:12]))
        print(f'{a.n} cases, {skipped} runaways skipped, {bad} mismatches')
        return 1 if bad else 0
    vecs = []
    for i in range(a.n):
        st = fam[0](r)
        e, g, d_ = compare(o, st, fam)
        if d_ is None:
            continue
        if d_:
            print(f'case {i} mismatches; not exported'); continue
        vecs.append({'case': 'field', 'family': a.family, 'state': st, 'expect': e})
    so = hashlib.sha256(open(DEFAULT_SO, 'rb').read()).hexdigest()
    json.dump({'schema': SCHEMA, 'seed': a.seed, 'so_sha256': so, 'vectors': vecs},
              open(a.out, 'w'), separators=(',', ':'))
    print(f'wrote {len(vecs)} vectors to {a.out}')
    return 0



# ================================================================== family evref ====
from ffd.field import event_refs as ER  # noqa: E402

REF_NATIVE = NATIVE + tuple(FN + n for n in (
    '12GetReferenceEiiii', '17GetReferenceCharaEiii', '17GetReferenceEventEiii', '15GetReferenceMapEiii',
    '23GetCurrentEventInfoLineEi', '18GetPrevEventInfoIDEi', '20GetPrevEventInfoLineEi',
    '18GetRootEventInfoIDEi', '20GetRootEventInfoLineEi', '19GetEventActiveStateEi',
    '23EventOptionToCharaFlagsEi', '17GetCharaImageInfoEi', '11ToMoveCellXEiii', '11ToMoveCellYEiii',
    '16CheckEventActiveEi')) + ('_ZN9GameClass11GetMemberNoEi', '_ZN9GameClass14IsAbilityLearnEii')
PLAYER_ID = 125
REF_COMBOS = {4: [(0, i) for i in (0, 1)] + [(1, i) for i in range(3)] + [(2, i) for i in range(17)] +
              [(3, i) for i in range(4)] + [(4, i) for i in range(5)] + [(5, i) for i in (0, 5, 60, 127, 128)] +
              [(6, 0), (6, 0), (6, 0), (6, 1)] + [(7, i) for i in range(5)],
              6: [(0, i) for i in range(12)] + [(0, 4)] * 6 + [(1, i) for i in range(23)] + [(2, 0)] +
              [(3, i) for i in range(4)] + [(4, i) for i in range(11)],
              0x11: [(0, i) for i in range(12)] + [(1, 0), (1, 1)]}
DIRS_SYM = FN + '16s_MoveDirToMovesE'
PASS_SYM = FN + '12GetPassFlagsEPiiiii'


def _chara_rec(r, eid):
    return {'id': eid, 'flags': r.choice((0, 0x4000, 0xc0, r.getrandbits(16))), 'act': eid, 'ast': r.choice((0, 4)),
            'x': r.randrange(-1, 9), 'y': r.randrange(-1, 9), 'layer': r.choice((0, 0, 1, 2, -1)),
            'dir': r.randrange(4), 'image': r.randrange(4), 'step': r.randrange(3), 'steps': r.randrange(3),
            'move_id': r.choice((eid, 0, 7)), 'ac': r.getrandbits(16), '1c': r.getrandbits(8)}


CH_OFF = {'id': 0, 'flags': 0x48, 'act': 0x70, 'ast': 0x74, 'x': 0xc, 'y': 0x10, 'layer': 8, 'dir': 0x60,
          'image': 4, 'step': 0x44, 'steps': 0x68, 'move_id': 0x50, 'ac': 0xac, '1c': 0x1c}


def gen_ref(r):
    st = gen(r)
    st['family'] = 'evref'
    for e in st['events']:
        h = bytearray.fromhex(e['header'])
        h[6], h[0x2f] = r.getrandbits(8), r.getrandbits(8)
        e['header'] = h.hex()
    ids = [S.buff_word(bytes.fromhex(e['header']), 0) for e in st['events']]
    st['charas'] = [_chara_rec(r, S.buff_word(bytes.fromhex(e['header']), 0)) for e in st['events']
                    if bytes.fromhex(e['header'])[7] == 0]
    st['charas'].append(_chara_rec(r, PLAYER_ID))
    n = len(st['events'])
    st['pre'] = []
    for _ in range(r.randint(0, 6)):
        i = r.randrange(n)
        st['pre'].append([i, r.choice((1, 3)), r.choice((0, 1)), r.randrange(n), r.randrange(6), 0, 0])
    st['cur'] = r.choice(([-1, -1], [r.randrange(n), r.randrange(n)]))
    st['trig'] = [[r.choice((0x13, 0x14, 1)), r.choice([0, 7] + ids)] for _ in range(r.randint(0, 3))]
    st['map'] = {'w': r.choice((0, 5, 8)), 'h': r.choice((0, 6, 8)),
                 'layers': [[r.choice((0, 1)), r.choice((0, 1))] for _ in range(r.randint(0, 3))]}
    st['dirs'] = [r.choice((-1, 0, 1)) for _ in range(16)]
    st['pass'] = r.choice((0, 0x1f, 0x3c, -5, r.getrandbits(8)))
    st['members'] = {}
    for mb in range(24):
        if r.random() < 0.4:
            continue
        st['members'][str(mb)] = {hex(o): r.getrandbits(32) for o in
                                  (0x30, 0x34, 0x4c, 0x50, 0x54, 0x58, 0x9c, 0xa0, 0xc4, 0xc8, 0xec, 0xf0,
                                   0x114, 0x118, 0x11c, 0x120, 0x134, 0x1f0, 0x1f4, 0x1f8, 0x1fc, 0x200,
                                   0x204, 0x208, 0x20c, 0x210, 0x214, 0x218, 0x21c, 0x220, 0x304, 0x308)}
        st['members'][str(mb)]['0x34'] &= 3
    st['side'] = r.randrange(3)
    st['party'] = [[r.choice((-1, r.randrange(24))) for _ in range(8)] for _ in range(3)]
    st['bag'] = r.randrange(3)
    st['abil'] = [r.getrandbits(8) for _ in range(48)]
    st['mapf'] = {hex(o): r.getrandbits(16) for o in (0xad0, 0xac0, 0xad8, 0xae0, 0xdc58, 0xae8, 0xadc, 0xae4,
                                                      0xad4, 0xdc5c, 0xaec)}
    st['mapf']['0xac0'] = r.randrange(5)
    st['mapb'] = [r.getrandbits(8), r.getrandbits(8)]
    st['areas'] = [r.getrandbits(8) for _ in range(30)]
    st['images'] = [r.getrandbits(16) for _ in range(12)]
    tgt = r.choice((4, 6, 6, 6, 0x11))
    present = [int(k) for k in st['members']] or [0]
    combos = REF_COMBOS[tgt]
    k, i = r.choice(combos) if r.random() < 0.9 else (r.randrange(-1, 9), r.randrange(-1, 0x18))
    if tgt == 4:
        call = [4, r.choice(present) if r.random() < 0.85 else r.choice((24, -1, 30)), k, i]
    elif tgt == 6:
        cids = [c['id'] for c in st['charas']]
        eid = r.choice(cids) if k in (1, 3, 4) and r.random() < 0.8 else r.choice(ids + [PLAYER_ID])
        call = [6, eid, k, i]
        if (k, i) == (0, 4) and eid != PLAYER_ID:
            j = ids.index(eid)
            if r.random() < 0.4:                             # a record runs it
                root = r.randrange(n)
                st['pre'].append([root, 1, 0, j, 0, 0, 0])
            c = next((c for c in st['charas'] if c['id'] == eid), None)
            if c and r.random() < 0.6:
                c['step'] = c['steps'] = 1
                if r.random() < 0.6:
                    st['trig'].append([0x14, c['move_id']])
        if eid == PLAYER_ID and (k, i) == (0, 4) and r.random() < 0.5:
            st['trig'].append([0x13, 0])
    else:
        call = [0x11, r.randrange(5), k, i]
    st['call'] = call
    return st


def _ref_install(o, st):
    _install(o, st)
    F, A = o.F, o.A
    for k, c in enumerate(st['charas']):
        a = F + S.CHARAS + k * S.CHARA_SIZE
        for name, off in CH_OFF.items():
            o.w32(a + off, c[name])
        if c['id'] == PLAYER_ID:
            o.w64(F + 0x9a68, a)
    const = o.r64(F + 0xfbc0)
    o.w8(const + 0xb, PLAYER_ID)
    o.w32(F + S.FRAME, st['cur'][0]); o.w32(F + S.FRAME + 4, st['cur'][1])
    for t, p in st['trig']:
        o.call(FN + '10AddTriggerEii', F, t, p)
    mp = st['map']
    o.w32(F + ER.MAP_W, mp['w']); o.w32(F + ER.MAP_H, mp['h']); o.w32(F + ER.N_LAYERS, len(mp['layers']))
    lt = o.alloc(0x28 * max(1, len(mp['layers'])))
    for k, (wx, wy) in enumerate(mp['layers']):
        o.w8(lt + 0x28 * k + 3, wx); o.w8(lt + 0x28 * k + 4, wy)
    o.w64(F + 0xdc40, lt)
    dirs = o.syms[DIRS_SYM]
    for k, v in enumerate(st['dirs']):
        o.w32(dirs + 4 * k, v)
    o.retval[PASS_SYM] = st['pass']
    for mb, words in st['members'].items():
        base = A + ER.MEMBER_BASE + int(mb) * ER.MEMBER_SIZE
        for off, v in words.items():
            o.w32(base + int(off, 16), v)
    o.w32(A + ER.PARTY_SIDE, st['side'])
    for s, row in enumerate(st['party']):
        for k, v in enumerate(row):
            o.w32(A + ER.PARTY_TABLE + 0x20 * s + 4 * k, v)
    o.w32(A + ER.BAG_IN_USE, st['bag'])
    o.write(A + ER.ABILITY_BAGS, bytes(st['abil']))
    for off, v in st['mapf'].items():
        o.w32(F + int(off, 16), v)
    o.w8(F + 0xdc30, st['mapb'][0]); o.w8(F + 0xdc31, st['mapb'][1])
    ar = o.alloc(4 * len(st['areas']))
    for k, v in enumerate(st['areas']):
        o.w32(ar + 4 * k, v)
    o.w64(F + 0xac8, ar)
    for k, v in enumerate(st['images']):
        o.w32(F + ER.IMAGE_INFO + 4 * k, v)


def arm_ref(o, st):
    o.native = REF_NATIVE
    try:
        _ref_install(o, st)
        v = o.call(FN + '12GetReferenceEiiii', o.F, *st['call']) & 0xFFFFFFFF
    finally:
        o.native = NATIVE
    hooks = [[a[2] & 0xFFFFFFFF, o.s32(a[3]), o.s32(a[4])] for n, a in o.calls if n == PASS_SYM]
    return {'value': v, 'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'pass': hooks,
            'null': len(o.null_hits)}


def model_ref(st):
    sched, _ = build(st)
    m = sched.m
    for k, c in enumerate(st['charas']):
        a = S.CHARAS + k * S.CHARA_SIZE
        for name, off in CH_OFF.items():
            m.w32(a + off, c[name])
    m.w32(S.FRAME, st['cur'][0]); m.w32(S.FRAME + 4, st['cur'][1])
    for t, p in st['trig']:
        sched.add_trigger(t, p)
    mp = st['map']
    m.w32(ER.MAP_W, mp['w']); m.w32(ER.MAP_H, mp['h']); m.w32(ER.N_LAYERS, len(mp['layers']))
    for off, v in st['mapf'].items():
        m.w32(int(off, 16), v)
    m.fc[0xdc30], m.fc[0xdc31] = st['mapb']
    for k, v in enumerate(st['images']):
        m.w32(ER.IMAGE_INFO + 4 * k, v)
    g = ER.GameMem()
    for mb, words in st['members'].items():
        base = ER.MEMBER_BASE + int(mb) * ER.MEMBER_SIZE
        for off, v in words.items():
            struct.pack_into('<I', g.b, base + int(off, 16), v & 0xFFFFFFFF)
    struct.pack_into('<i', g.b, ER.PARTY_SIDE, st['side'])
    for s, row in enumerate(st['party']):
        for k, v in enumerate(row):
            struct.pack_into('<i', g.b, ER.PARTY_TABLE + 0x20 * s + 4 * k, v)
    struct.pack_into('<i', g.b, ER.BAG_IN_USE, st['bag'])
    g.b[ER.ABILITY_BAGS:ER.ABILITY_BAGS + len(st['abil'])] = bytes(st['abil'])
    prints, passes = [], []
    t, p2, k, i = st['call']

    def pf(eid, layer, x, y):
        passes.append([layer & 0xFFFFFFFF, x, y])
        return st['pass']
    if t == 4:
        v = ER.get_reference_chara(g, p2, k, i, prints)
    elif t == 6:
        v = ER.get_reference_event(sched, p2, k, i, player_id=PLAYER_ID, dirs=st['dirs'],
                                   layers=st['map']['layers'], pass_flags=pf, prints=prints)
    else:
        v = ER.get_reference_map(m, k, i, st['areas'], prints)
    return {'value': v & 0xFFFFFFFF, 'prints': len(prints) + m.prints, 'pass': passes, 'null': 0}



# ================================================================== family retail ====
# Whole retail events: the user's own map + the common events, run frame by frame.  Every
# command's effect is captured on the ARM side (FieldClass and GameClass before / after
# MoveScript); the model replays the captured effect for the commands it has no op model for
# and runs the op models for the others (checking them against the capture).  What is
# compared is the *scheduler*: which command runs when, the record stacks, the waits, the
# trigger queue, the modes and the variables.  Nothing is exported (the scripts are retail).

MODEL_CODES = (0x3f, 0x40, 0x57, 0x66, 0x67, 0x32, 0x6b, 0x04)
SIMPLE_TARGETS = (1, 2, 3, 9, 10, 0x10)       # (0xf draws GameClass::Rand: replayed, not re-drawn)
PAUSE_END = {3: 0x20, 5: 0xb, 6: 0x22}
FC_SIZE, GC_SIZE = 0x10000, 0x50000
PTR_WORDS = (0xf3d0, 0xf3e0, 0xf3e8, 0xf3f0, 0xf418, 0xf420, 0x9a68, 0xfbc0, 0xac8, 0xdc40, 0xf400, 0xf408,
             0xf410, 0xdaf0, 0xfbd8)


def model_checked(op):
    c = op[0]
    if c in MODEL_CODES:
        return True
    if c == 0x03 and len(op) >= 17 and op[2] == 0:
        return op[1] in SIMPLE_TARGETS
    if c == 0x3d and len(op) >= 26 and op[1] == 0:
        return op[3] in SIMPLE_TARGETS and op[0xd] in SIMPLE_TARGETS
    return False


#: the GameClass windows an event op can write (flags, story, members, party, bags, app flags)
GC_WINDOWS = ((0x169c0, 0x169d0), (0x19fe0, 0x26000), (0x34470, 0x34480), (0x4de80, 0x4dee0))


def _gc_read(o):
    return [o.read(o.A + lo, hi - lo) for lo, hi in GC_WINDOWS]


class RetailOracle(EventOracle):
    MS = None

    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.MS = self.syms[FN + '10MoveScriptEPcPi']
        self.effects = None
        self._ret = None

    def _hook(self, uc, addr, size, ud):
        if self.effects is not None:
            if addr == self.MS:
                F = self.F
                op_ptr = uc.reg_read(UC_ARM64_REG_X1)
                n = 64
                self._pre = (self.read(op_ptr, n), self.read(F, FC_SIZE), _gc_read(self),
                             len(self.calls))
                self._ret = uc.reg_read(UC_ARM64_REG_X30)
            elif addr == self._ret:
                op, fc0, gc0, ncalls = self._pre
                self.effects.append({'fc0': fc0, 'fc1': self.read(self.F, FC_SIZE),
                                     'gc0': gc0, 'gc1': _gc_read(self),
                                     'op': op, 'calls': [c[0] for c in self.calls[ncalls:]]})
                self._ret = None
        return super()._hook(uc, addr, size, ud)


def retail_state(files_events, commons, n_frames=40, player=(0, 1, 1), seed=0):
    """A retail run's input: the map's events + the commons, a party, the player spot."""
    r = random.Random(seed)
    evs = [{'header': bytes(e['header']).hex(), 'scripts': [bytes(x).hex() for x in e['scripts']]}
           for e in list(files_events) + list(commons)]
    charas = []
    for e in files_events:
        h = bytes(e['header'])
        if h[7] == 0:
            charas.append([S.buff_word(h, 0), 0, 0, 0])
    charas.append([PLAYER_ID, 0x4000, 0, 0])
    st = {'family': 'retail', 'party_ids': [0, 1, 2, 3, -1], 'control_pos': 0, 'member_num': 4,
          'items': {}, 'n_map': len(files_events), 'events': evs, 'charas': charas, 'fc': {},
          'fc0': '00' * 12, 'dc35': 0, 'gc': {}, 'timer_max': 100000,
          'rand': [r.getrandbits(31) for _ in range(400)], 'pre': [],
          'player': list(player), 'n_frames': n_frames}
    st['fc'][hex(S.MODE)] = st['fc'][hex(S.NEXT_MODE)] = 0x20000
    c = bytearray(FC_CONST_LEN)
    c[0x0b], c[0x27], c[0x28] = PLAYER_ID, 2, 8            # field_constant.md §2.1 / §2.3
    c[0x89:0x8b] = _s16b(0); c[0x8b:0x8d] = _s16b(9999)
    c[S.TIMER_MAX:S.TIMER_MAX + 4] = _s32b(st['timer_max'])
    st['const'] = c.hex()
    return st


def _auto_inject(waits, pending):
    """The environment's answer to the waits (both sides use the ARM-side list)."""
    out = list(pending)
    for i, (idx, k, v) in enumerate(waits):
        if k in (0, 1, 0xb) or not 0 <= k < len(S.WAIT_TRIGGER):
            continue
        t = S.WAIT_TRIGGER[k]
        p = v if k in (0xd, 0xf, 0x11, 0x12) else 0x10 if k == 2 else 0      # key 0x10: confirm
        if [t, p] not in out:
            out.append([t, p])
    return out


RETAIL_WHOLE_HOOKS = ('_ZN9GameClass15SaveSuspendDataEv', FN + '10MovePlayerEv')


def _retail_whole_snap(r32, r8, calls):
    return {'words': [r32(off) for off in (FR.FRAMES, FR.MENU_WAIT)],
            'bytes': [r8(off) for off in (FR.MAP_NAME, FR.SUSPEND_SAVED, FR.TRIG_CLEARED)],
            'calls': [c for c in calls if c in RETAIL_WHOLE_HOOKS]}


def _retail_whole_setup(o, st):
    F, A = o.F, o.A
    o.w32(A + FR.GC_MENU_ENABLE, 1)
    btn = [o.alloc(0x100) for _ in range(2)]
    o.w64(F + 0xfbe8, btn[0]); o.w64(F + 0xfbf0, btn[1])
    widget = o.alloc(0x100); o.w64(F + 0xfbd8, widget)
    o.w64(F + 0xfbe0, o.alloc(0x100))
    o.retval['_Z12GetTouchInfov'] = o.alloc(0x40)
    o.w8(o.syms['g_IsE3Mode'], 0)
    o.buttons = btn


def arm_retail(o, st):
    _install(o, st)
    F = o.F
    if st.get('whole'):
        _retail_whole_setup(o, st)
    for k, c in enumerate(st['charas']):
        if c[0] == PLAYER_ID:
            o.w64(F + 0x9a68, F + S.CHARAS + k * S.CHARA_SIZE)
    o.w8(o.r64(F + 0xfbc0) + 0xb, PLAYER_ID)
    frames, log = [], []
    pending = []
    o.effects = []
    try:
        for f in range(st['n_frames']):
            layer, x, y = st['player']
            pl = o.r64(F + 0x9a68)
            o.w32(pl + 8, layer); o.w32(pl + 0xc, x); o.w32(pl + 0x10, y)
            o.retval[FN + '15IsPlayerMoveEndEv'] = 0
            o.retval['_ZN9GameClass10KeyTriggerEi'] = 0
            nm = o.r32(F + S.NEXT_MODE)
            if nm >> 16 in PAUSE_END:                      # the pause runs and returns
                pending = [[PAUSE_END[nm >> 16], 0]]
                for off in (S.MODE, S.NEXT_MODE):
                    o.w32(F + off, 0x20000)
                o.w32(F + S.MODE_PARAM, 0); o.w32(F + S.NEXT_PARAM, 0)
                log.append(['pause', nm])
            elif nm == 0x40000 and st.get('after_battle') and not log_has(log, 'battle'):
                _arm_battle_return(o, st)                   # ModeBattlePause end → init_reload
                log.append(['battle', nm])
                frames.append({'reload': _snapshot(o, st, [])})
                continue
            elif nm >> 16 != 2:
                frames.append({'stop': nm})
                break
            if o.r32(F + S.MODE) != o.r32(F + S.NEXT_MODE):
                o.call(FN + '10UpdateModeEv', F, max_ins=MAX_INS)
            waits = [[o.r32(o.waits[i] + 4 * k, True) for k in range(3)] for i in range(len(st['events']))]
            inject = _auto_inject(waits, pending)
            pending = []
            for t, p in inject:
                o.call(FN + '10AddTriggerEii', F, t, p)
            o.effects = []
            if st.get('whole'):                              # ModeMain → MoveMainProcess natively
                o.native = FRAME_NATIVE
                try:
                    o.call(FN + '8ModeMainEv', F, max_ins=MAX_INS)
                finally:
                    o.native = NATIVE
                if o.uc.reg_read(UC_PC) != RET_SENTINEL:
                    raise S.Runaway('ModeMain')
                n = o.r32(F + S.TRIG_COUNT)
                trig = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                        for k in range(n)]
                eff = o.effects
                o.effects = []
                snap = _snapshot(o, st, trig)
                snap['whole'] = _retail_whole_snap(lambda off: o.r32(F + off), lambda off: o.r8(F + off),
                                                   [c for c, _ in o.calls])
                snap['trace'] = [[S._s32(struct.unpack_from('<i', e['fc0'], S.FRAME)[0]),
                                  struct.unpack_from('<i', e['fc0'], S.FRAME + 12)[0], e['op'][0]] for e in eff]
                frames.append({'inject': inject, 'snap': snap, 'effects': eff})
                continue
            for sym in ('15CheckRangeEventEv', '9MoveEventEv'):
                o.call(FN + sym, F, max_ins=MAX_INS)
                if o.uc.reg_read(UC_PC) != RET_SENTINEL:
                    raise S.Runaway(sym)
            n = o.r32(F + S.TRIG_COUNT)
            trig = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(n)]
            eff = o.effects
            o.effects = None
            for sym in ('11MoveTriggerEv', '9MoveTimerEv', '8ModeMainEv'):
                o.call(FN + sym, F, max_ins=MAX_INS)
            o.effects = []
            snap = _snapshot(o, st, trig)
            snap['trace'] = [[S._s32(struct.unpack_from('<i', e['fc0'], S.FRAME)[0]),
                              struct.unpack_from('<i', e['fc0'], S.FRAME + 12)[0], e['op'][0]] for e in eff]
            frames.append({'inject': inject, 'snap': snap, 'effects': eff})
    finally:
        o.effects = None
    vm = {hex(off): o.r32(F + off) for off in range(0xe460, S.TRIG_COUNT, 4) if o.r32(F + off)}
    gcw = {hex(k): o.r32(o.A + k) for k in GC_WORDS if o.r32(o.A + k)}
    target = [o.r32(F + 0xc50 + 4 * k, True) for k in range(5)]
    return {'frames': frames, 'log': log, 'null': len(o.null_hits), 'vm': vm, 'gcw': gcw, 'target': target}


def select_clear(vm):
    """InitFlagAndVariableOfSelect on a word dict: flag bank 2, variable banks 2 and 3."""
    out = dict(vm)
    for base, n in ((VM.FLAG_BASE[2][0], 3), (VM.VAR_BASE[2][0], 32), (VM.VAR_BASE[3][0], 24)):
        for k in range(n):
            out.pop(hex(base + 4 * k), None)
    return out


def log_has(log, what):
    return any(x[0] == what for x in log)


def encode_map_file(events):
    """A map file LoadMap can read back: EDO 0, then the event pack."""
    out = bytearray(4) + bytes([len(events)])
    for e in events:
        h = bytes.fromhex(e['header'])[:0x3f].ljust(0x3f, b'\0')
        sc = [bytes.fromhex(x) for x in e['scripts']]
        out += h + len(sc).to_bytes(2, 'big') + b''.join(bytes([len(x)]) + x for x in sc)
    return bytes(out)


def _libc(o):
    """_MALLOC / memcpy / memset for the natively run loaders."""
    def memcpy(a):
        if a[2] & 0xffffffff:
            o.write(a[0], o.read(a[1], a[2] & 0xffffffff))
        return a[0]

    def memset(a):
        if a[2] & 0xffffffff:
            o.write(a[0], bytes([a[1] & 0xff]) * (a[2] & 0xffffffff))
        return a[0]
    o.retval['memcpy'] = memcpy
    o.retval['memset'] = memset
    o.retval['_Z7_MALLOCi'] = lambda a: o.alloc(max(16, a[0] & 0xffffffff), 16)


def _arm_battle_return(o, st):
    """What ModeBattlePause's end does, then the init_reload frame: SetMapChange(3, the
    current map, −1, 0, 0, 0, reload) + battle_end, UpdateMode (→ InitInit), ModeInit
    (→ InitFlagAndVariableOfReload, LoadMap reload), UpdateMode back to main."""
    F = o.F
    buf = encode_map_file(st['events'][:st['n_map']])
    ba = o.alloc(len(buf) + 16); o.write(ba, buf)
    o.retval['_ZN9GameClass24ReadBuffPackAndHeaderMapEi'] = ba
    _libc(o)
    o.retval['_Z12GetTouchInfov'] = o.alloc(0x800)
    o.w64(F + 0xfbd8, 0)
    anim = o.alloc(64); o.w32(anim, 2); o.w64(o.A + 0x4de70, anim)
    commons = st['events'][st['n_map']:]
    nc = len(commons)
    hp, sp, cp = o.alloc(8 * max(nc, 1)), o.alloc(8 * max(nc, 1)), o.alloc(4 * max(nc, 1))
    for i in range(nc):
        o.w64(hp + 8 * i, o.r64(o.r64(F + 0xf3e0) + 8 * (st['n_map'] + i)))
        o.w64(sp + 8 * i, o.r64(o.r64(F + 0xf3f0) + 8 * (st['n_map'] + i)))
        o.w32(cp + 4 * i, len(commons[i]['scripts']))
    o.w64(F + 0xf408, hp); o.w64(F + 0xf410, sp); o.w64(F + 0xf400, cp)
    o.native = RELOAD_NATIVE + tuple(k for k in o.syms if k.startswith('_ZN11StringArray')) + \
        (FN + '12SetMapChangeEiiiiiibb',)
    try:
        o.call(FN + '12SetMapChangeEiiiiiibb', F, 3, o.r32(F + ML.CUR_MAP), -1, 0, 0, 0, 1, max_ins=MAX_INS)
        o.call(FN + '10AddTriggerEii', F, 8, 0)
        for sym in ('10UpdateModeEv', '8ModeInitEv', '10UpdateModeEv'):
            o.call(FN + sym, F, max_ins=MAX_INS)
    finally:
        o.native = NATIVE
    # the harness's view of the rebuilt tables
    n = o.r32(F + 0xf3d8) + o.r32(F + 0xf3f8)
    wt, stk, sc = o.r64(F + 0xf3d0), o.r64(F + 0xf418), o.r64(F + 0xf420)
    o.waits = [o.r64(wt + 8 * i) for i in range(n)]
    o.stacks = [[o.r64(o.r64(stk + 8 * i) + 8 * j) for j in range(S.STACK_DEPTH)] for i in range(n)]
    o.stk_cnt = sc


def _model_battle_return(sched, st):
    m = sched.m
    for k, v in enumerate((m.r32(ML.CUR_MAP), -1, 0, 0, 0, 1)):
        m.w32(ML.MAP_CHANGE + 4 * k, v)
    sched.hooks.append(('GameClass::ModeChange', 3))
    m.prints += 3
    sched.set_next_mode(0x10003, 0)
    sched.add_trigger(8, 0)
    _sync_trig_mem(sched)
    const = st['const_bytes']
    from ffd.field import flow_ops as FLo
    hooks = []
    ML.update_mode(m, const, hooks, FLo.get_color)
    commons = sched.events[st['n_map']:]
    buf = encode_map_file(st['events'][:st['n_map']])
    loaded = ML.mode_init(m, m.gc, const, read_map=lambda mid: buf, commons=commons, control_pos=0,
                          player=sched.chara_of(PLAYER_ID), hooks=hooks)
    ML.update_mode(m, const, hooks, FLo.get_color)
    n = len(loaded.events)
    sched.events = loaded.events
    sched.slots = [[[0] * 7 for _ in range(S.STACK_DEPTH)] for _ in range(n)]
    sched.counts = [0] * n
    sched.waits = [[i, 0, 0] for i in range(n)]
    tn = S._s32(m.r32(S.TRIG_COUNT))
    sched.triggers = [(S._s32(m.r32(S.TRIG_BASE + 8 * k)), S._s32(m.r32(S.TRIG_BASE + 8 * k + 4))) for k in range(tn)]


def _apply(m, fc1, gc1, gc0):
    keep = {off: m.fc[off:off + 8] for off in PTR_WORDS}
    m.fc[:] = fc1
    for off, b in keep.items():
        m.fc[off:off + 8] = b
    for (lo, hi), b0, b1 in zip(GC_WINDOWS, gc0, gc1):
        if b0 == b1:
            continue
        for k in range(0, hi - lo, 4):
            if b1[k:k + 4] != b0[k:k + 4]:
                m.gc[lo + k] = struct.unpack_from('<I', b1, k)[0]


def _fc_diff(a, b):
    out = []
    for lo, hi in FC_RANGES:
        for off in range(lo, hi, 4):
            if off in PTR_WORDS or off - 4 in PTR_WORDS:
                continue
            if a[off:off + 4] != b[off:off + 4]:
                out.append(hex(off))
    return out


def model_retail(st, exp):
    """Replay: returns (list of scheduler differences, per-op check counts)."""
    st = dict(st, const_bytes=bytes.fromhex(st['const']))
    sched, used = build(st)
    m = sched.m
    stats = {'model_ops': 0, 'model_op_mismatch': [], 'replayed': 0, 'diverged': []}
    queue = []

    def op_runner(sc, op, frame):
        if not queue:
            stats['diverged'].append('extra command'); raise S.Runaway('extra command')
        e = queue.pop(0)
        if bytes(op[:8]) != e['op'][:min(8, len(op))][:len(op[:8])]:
            stats['diverged'].append(f'op {op[:4].hex()} != {e["op"][:4].hex()}')
        sc.set_frame(frame)
        _sync_trig_mem(sc)
        d = _fc_diff(m.fc, e['fc0'])
        if d:
            stats['diverged'].append(f'pre-state of op {op[0]:#x}: {d[:6]}')
        if model_checked(op):
            SO.run_op(sc, op, frame, m.gc, rand=lambda n: 0)
            sc.set_frame(frame)
            stats['model_ops'] += 1
            dd = _fc_diff(m.fc, e['fc1'])
            if dd:
                stats['model_op_mismatch'].append((op.hex(), dd[:6]))
        stats['replayed'] += 1
        _apply(m, e['fc1'], e['gc1'], e['gc0'])
        n = S._s32(m.r32(S.TRIG_COUNT))
        sc.triggers[:] = [(S._s32(m.r32(S.TRIG_BASE + 8 * k)), S._s32(m.r32(S.TRIG_BASE + 8 * k + 4)))
                          for k in range(max(0, min(n, S.TRIG_MAX)))]
        frame[:] = sc.frame()
    sched.run_op = op_runner
    sched.budget = BUDGET
    whole_btn = (FR.Button(), FR.Button())
    if st.get('whole'):
        m.gc[FR.GC_MENU_ENABLE] = 1
    for k, c in enumerate(st['charas']):
        pass
    diffs = []
    for fi, fr in enumerate(exp['frames']):
        if 'reload' in fr:
            _model_battle_return(sched, st)
            snap = _msnap(sched, [])
            for off in PTR_WORDS:
                snap['fc'].pop(hex(off), None); snap['fc'].pop(hex(off + 4), None)
            want = dict(fr['reload'])
            want.pop('gc', None); snap.pop('gc', None)
            d = _diff(want, snap, f'frame {fi} (battle return)')
            if d:
                diffs += d[:8]
                break
            continue
        if 'stop' in fr:
            if m.r32(S.NEXT_MODE) != fr['stop']:
                diffs.append(f'frame {fi}: stop {fr["stop"]:#x} vs model next mode {m.r32(S.NEXT_MODE):#x}')
            break
        layer, x, y = st['player']
        w = sched.world
        w.player = (layer, x, y); w.player_move_end = False; w.key_select = False
        w.message_select = False
        nm = m.r32(S.NEXT_MODE)
        if nm >> 16 in PAUSE_END:
            for off in (S.MODE, S.NEXT_MODE):
                m.w32(off, 0x20000)
            m.w32(S.MODE_PARAM, 0); m.w32(S.NEXT_PARAM, 0)
        if m.r32(S.MODE) != m.r32(S.NEXT_MODE):
            update_mode(sched)
        for t, p in fr['inject']:
            sched.add_trigger(t, p)
        queue[:] = list(fr['effects'])
        trace = []
        orig = sched.move_event_script
        if st.get('whole'):
            sched.move_event_script = lambda rec, _o=orig, _t=trace: (_t.append(
                [rec[S.R_EVENT], rec[S.R_LINE], sched.events[rec[S.R_EVENT]].scripts[rec[S.R_LINE]][0]])
                if len(sched.events[rec[S.R_EVENT]].scripts) > rec[S.R_LINE] else None, _o(rec))[1]
            pl = S.CHARAS + st['player_slot'] * S.CHARA_SIZE
            env = FR.Env(player_action=S._s32(m.r32(pl + 0x44)) < S._s32(m.r32(pl + 0x68)),
                         player_state_event=m.r32(pl + 0x74) == 4)
            hooks = []
            sched.hooks = hooks
            try:
                FR.mode_main(sched, st['const_bytes'], env, hooks, whole_btn[0], whole_btn[1])
            except S.Runaway as ex:
                diffs.append(f'frame {fi}: {ex}')
                break
            finally:
                sched.move_event_script = orig
            sched.mirror_triggers()
            snap = _msnap(sched, [list(x) for x in sched.triggers])
            snap['trace'] = trace
            snap['whole'] = _retail_whole_snap(m.r32, lambda off: m.fc[off], [
                {'GameClass::SaveSuspendData': '_ZN9GameClass15SaveSuspendDataEv',
                 'FieldClass::MovePlayer': FN + '10MovePlayerEv'}.get(h[0]) for h in hooks])
            for off in PTR_WORDS:
                snap['fc'].pop(hex(off), None); snap['fc'].pop(hex(off + 4), None)
            want = dict(fr['snap'])
            want.pop('gc', None); snap.pop('gc', None)
            d = _diff(want, snap, f'frame {fi}')
            if d:
                diffs += d[:8]
                break
            if queue:
                diffs.append(f'frame {fi}: {len(queue)} captured commands not run by the model')
                break
            continue

        def mes(rec, _o=orig, _t=trace):
            if len(sched.events[rec[S.R_EVENT]].scripts) > rec[S.R_LINE]:
                _t.append([rec[S.R_EVENT], rec[S.R_LINE], sched.events[rec[S.R_EVENT]].scripts[rec[S.R_LINE]][0]])
            return _o(rec)
        sched.move_event_script = mes
        try:
            sched.check_range_event()
            sched.move_events()
        except S.Runaway as ex:
            diffs.append(f'frame {fi}: {ex}')
            break
        finally:
            sched.move_event_script = orig
        trig = [list(x) for x in sched.triggers]
        _sync_trig_mem(sched)
        sched.clear_triggers(); m.w32(S.TRIG_COUNT, 0)
        sched.move_timer()
        mode_main(sched)
        snap = _msnap(sched, trig)
        snap['trace'] = trace
        for off in PTR_WORDS:
            snap['fc'].pop(hex(off), None); snap['fc'].pop(hex(off + 4), None)
        want = dict(fr['snap'])
        for k in ('gc',):
            want.pop(k, None); snap.pop(k, None)
        d = _diff(want, snap, f'frame {fi}')
        if d:
            diffs += d[:8]
            break
        if queue:
            diffs.append(f'frame {fi}: {len(queue)} captured commands not run by the model')
            break
    return diffs, stats


def retail_main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('--obb', default=None)
    ap.add_argument('--maps', default='0,101')
    ap.add_argument('--frames', type=int, default=40)
    ap.add_argument('--group', type=int, default=None)
    ap.add_argument('--follow', type=int, default=0, help='follow this many map changes')
    ap.add_argument('--after-battle', action='store_true', help='return from the first battle (init_reload)')
    ap.add_argument('--whole', action='store_true',
                    help='whole frames: ModeMain → MoveMainProcess native (save common, autosave, map name)')
    ap.add_argument('--const', default=os.path.join(os.path.dirname(HERE), '..', 'Android', 'proper_obb',
                                                   'field_constant.dat'),
                    help="the user's field_constant.dat (read in memory only; --whole needs it)")
    a = ap.parse_args(argv)
    import pickle
    cache = os.path.expanduser('~/retail_events.pkl')
    if os.path.exists(cache):
        maps = pickle.load(open(cache, 'rb'))
    else:
        from ffd.android_export.ffsmith_bake import _FolderFiles, iter_android_maps
        from ffd.events.android import parse_android_event_pack
        import handover_oracle as HOR
        maps = {}
        for g, _p, mid, raw in iter_android_maps(_FolderFiles(a.obb or os.path.dirname(HOR.RETAIL_FORM))):
            rr = parse_android_event_pack(raw)
            if not rr['parse_error']:
                maps.setdefault(mid, {})[g] = rr
    commons = maps[10000][sorted(maps[10000])[0]]['events']
    o = RetailOracle()
    total = {'events_run': 0}
    specs = []
    for spec in a.maps.split(','):
        chain = spec.split('>')
        specs += [(c, k > 0) for k, c in enumerate(chain)]
    carry = None
    follow = a.follow
    while specs:
        spec, chained = specs.pop(0)
        mid, *pos = spec.split(':')
        mid = int(mid)
        gs = maps[mid]
        g = a.group if a.group in gs else sorted(gs)[0]
        evs = gs[g]['events']
        if pos:
            player = tuple(int(v) for v in pos[0].split('/'))
        else:
            b7 = [e for e in evs if e['boot'] == 7]
            h = bytes(b7[0]['header']) if b7 else bytes(evs[0]['header'])
            player = (h[0x2e], h[2], h[3])
        if chained:
            if carry is None:
                continue
            player = (carry['target'][1], carry['target'][2], carry['target'][3])
        st = retail_state(evs, commons, a.frames, player)
        st['after_battle'] = a.after_battle
        if a.whole:
            st['whole'] = True
            fcd = bytearray(open(a.const, 'rb').read()).ljust(FC_CONST_LEN, b'\0')[:FC_CONST_LEN]
            st['const'] = fcd.hex()                       # in memory only, never exported
            st['timer_max'] = struct.unpack_from('>i', fcd, S.TIMER_MAX)[0]
            st['player_slot'] = len(st['charas']) - 1
        if chained:
            st['fc'].update(select_clear(carry['vm']))
            st['gc'].update(carry['gcw'])
        carry = None
        try:
            exp = arm_retail(o, st)
        except S.Runaway as ex:
            print(f'map {mid}: ARM runaway {ex}')
            continue
        diffs, stats = model_retail(st, exp)
        ran = sum(len(f['snap']['trace']) for f in exp['frames'] if 'snap' in f)
        stop = next((f['stop'] for f in exp['frames'] if 'stop' in f), None)
        evset = sorted({(t[0]) for f in exp['frames'] if 'snap' in f for t in f['snap']['trace']})
        print(f'map {mid} group {g} player {player}: {len(exp["frames"])} frames, {ran} commands in '
              f'{len(evset)} events, stop={stop and hex(stop)}, pauses={len(exp["log"])}{" (battle return)" if log_has(exp["log"], "battle") else ""}, '
              f'model-checked ops {stats["model_ops"]} ({len(stats["model_op_mismatch"])} op mismatches), '
              f'scheduler diffs {len(diffs)}, divergences {len(stats["diverged"])}')
        if stop == 0x10000:
            carry = exp
            if follow > 0 and not specs:
                follow -= 1
                specs.append((str(exp['target'][0]), True))
        last = [f for f in exp['frames'] if 'snap' in f]
        if stop == 0x10000 and last:
            fcw = last[-1]['snap']['fc']
            print('    map change to', [S._s32(fcw.get(hex(0xc50 + 4 * k), 0)) for k in range(5)])
        if a.whole:
            snaps = [f['snap'] for f in exp['frames'] if 'snap' in f]
            ids = [S.buff_word(bytes.fromhex(st['events'][i]['header']), 0) for i in range(len(st['events']))]
            ran_ids = sorted({ids[t[0]] for sn in snaps for t in sn['trace']})
            print(f'    whole frames: autosaves {sum(sn["whole"]["calls"].count("_ZN9GameClass15SaveSuspendDataEv") for sn in snaps)}, '
                  f'MovePlayer frames {sum(1 for sn in snaps if FN + "10MovePlayerEv" in sn["whole"]["calls"])}, '
                  f'events run {[hex(x) for x in ran_ids]}')
        for d in diffs[:6] + stats['diverged'][:4]:
            print('   ', d)
        for x in stats['model_op_mismatch'][:4]:
            print('    op', x)
    return 0


_main0 = main


def main(argv=None):  # noqa: F811
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == 'retail':
        return retail_main(argv[1:])
    if argv and argv[0] == 'retail-headers':
        return retail_headers(argv[1:])
    return _main0(argv)



# ================================================================== family reload ====
# UpdateMode (→ InitInit) and ModeInit (→ LoadMap) for the four init modes, from a running
# field: synthetic VM state on every page, running event stacks, waits, triggers, charas,
# header overrides; a synthetic map file (ReadBuffPackAndHeaderMap stubbed) whose events
# LoadEventData parses natively.  Compared: every FieldClass word outside the presentation
# tables, the rebuilt event tables (headers, script counts, stacks, waits), the trigger
# queue, the GameClass story words, the ordered resource hooks and the print count.
from ffd.field import map_load as ML  # noqa: E402

RELOAD_NATIVE = NATIVE + tuple(FN + n for n in (
    '8ModeInitEv', '29InitFlagAndVariableOfContinueEv', '25InitFlagAndVariableOfLoadEv',
    '27InitFlagAndVariableOfReloadEv', '27InitFlagAndVariableOfSelectEv', '11GetFlagSizeEi',
    '15GetVariableSizeEi', '12SetFlagValueEiii', '7LoadMapEiiiiib', '13LoadEventDataEPciPS0_PS1_Pii',
    '13InitEventDataEib', '13InitEventInfoEv', '22InitEventObserveTargetEv', '22InitEventObserveTargetEPc',
    '12InitFadeInfoEv', '8InitInitEv', '20GetBootConditionNameEi')) + (
    '_ZN9GameClass10SetRomReadEPci', '_ZN9GameClass13RomReadIntBigEv', '_Z13createArray2Diii')
RELOAD_HOOKS = {FN + '14ReleaseProcessEv': 'FieldClass::ReleaseProcess',
                FN + '19ReleaseScriptButtonEv': 'FieldClass::ReleaseScriptButton',
                '_ZN9GameClass17LoadStoryGameDataEv': 'GameClass::LoadStoryGameData',
                '_ZN9GameClass24ReadBuffPackAndHeaderMapEi': 'GameClass::ReadBuffPackAndHeaderMap',
                FN + '11LoadMapInfoEPci': 'FieldClass::LoadMapInfo',
                FN + '9InitCharaEv': 'FieldClass::InitChara',
                FN + '10InitPlayerEiiii': 'FieldClass::InitPlayer',
                FN + '10InitScrollEv': 'FieldClass::InitScroll',
                '_ZN9GameClass16CreateDataBufferEPKc': 'GameClass::CreateDataBuffer',
                FN + '17LoadChipAttributeEPcii': 'FieldClass::LoadChipAttribute',
                FN + '14LoadCharaImageEPiii': 'FieldClass::LoadCharaImage',
                FN + '20InitEventDataOfCharaEPc': 'FieldClass::InitEventDataOfChara',
                FN + '16SetControlMemberEi': 'FieldClass::SetControlMember',
                FN + '16SetPaletteChangeEiiiiiib': 'FieldClass::SetPaletteChange',
                '_ZN14SoundCtrlClass11BGMFadeInitEv': 'SoundCtrlClass::BGMFadeInit',
                FN + '26ResetSystemMenuButtonStateEib': 'FieldClass::ResetSystemMenuButtonState'}
for _n in ('InitMiniMap', 'InitFar', 'InitBGLayerAnime', 'InitScrollInfo', 'InitScreenFilter', 'InitSelectInfo',
           'InitSentence', 'InitSentenceInfo', 'InitEffect', 'InitShakeInfo', 'LoadShadow'):
    RELOAD_HOOKS[FN + str(len(_n)) + _n + 'Ev'] = 'FieldClass::' + _n
PRESENTATION = ((0x3e68, 0x3e68 + 64 * 0xf0),)   # the chara animation controllers (LoadMap sets speeds)
RELOAD_PTRS = PTR_WORDS + (0xdaf0, 0xf408, 0xf410, 0xf400, 0xfbd8, 0x370, 0x378)


def _map_file(r, n_events):
    """A synthetic map file: [EDO be32][header bytes][count][events]."""
    head = bytes(r.getrandbits(8) for _ in range(r.randint(8, 40)))
    edo = len(head)
    body = bytearray([n_events])
    evs = []
    for j in range(n_events):
        h = bytearray(0x3f)
        h[0:2] = _s16b(r.randint(1, 60) if r.random() < 0.9 else j)
        h[2:6] = bytes([r.randrange(4), r.randrange(4), 1, 1])
        h[7] = r.choice((0, 1, 1))
        h[8] = r.choice((0, 1, 4, 5, 6, 7))
        for off in (9, 0xe, 0x13, 0x1c, 0x1f, 0x22):
            h[off] = int(r.random() < 0.15)
        h[0x2b:0x2d] = _s16b(r.randrange(300)); h[0x2d] = r.randrange(4)
        n = r.randint(0, 3)
        scripts = [bytes([r.choice((0x57, 0x03, 0x32))] + [r.getrandbits(8) for _ in range(r.randint(0, 5))])
                   for _ in range(n)]
        body += h + n.to_bytes(2, 'big') + b''.join(bytes([len(x)]) + x for x in scripts)
        evs.append((bytes(h), scripts))
    return (edo.to_bytes(4, 'big') + head + bytes(body)).hex()


def gen_reload(r):
    st = gen(r)
    st['family'] = 'reload'
    mode = r.choice((0x10000, 0x10003, 0x10003, 0x10001, 0x10002))
    st['prev_mode'] = r.choice((0x20000, 0x41000, 0x40100, mode))
    st['mode'] = mode
    st['mc'] = [r.choice((5, 101, 30000, -1)), r.choice((-1, 0, 1)), r.randrange(8), r.randrange(8), r.randrange(4),
                int(mode == 0x10003) if r.random() < 0.8 else r.randrange(2)]
    st['file'] = None if r.random() < 0.1 else _map_file(r, r.randint(0, 5))
    words = {}
    for off in range(0xe478, S.TRIG_COUNT, 4):
        if r.random() < 0.08:
            words[hex(off)] = r.getrandbits(32)
    for off in (0x5b1, 0x5b2):
        pass
    st['fc'].update(words)
    st['fc'][hex(VM.PAGE_REG)] = r.randrange(6)
    for off in (0xdc58, 0xdc5c, 0xae8, 0xaec, 0xad0, 0xad4, 0xdc48, 0xdc4c, 0xdc50, 0xdc54, 0xe464, 0xdc10,
                0xfbd0, 0xe468, 0xe46c, 0x9d78, 0xb24, 0xb34, 0xf9d0, 0xfa00, 0x34c, 0x344):
        st['fc'][hex(off)] = r.choice((0, 1, 7, r.getrandbits(16)))
    st['fc'][hex(0xdab0)] = r.choice((-1, 3)); st['fc'][hex(0xdac0)] = r.choice((-1, 4))
    st['bytes'] = {hex(o): r.getrandbits(8) for o in (0x5b0, 0x5b1, 0x5b2, 0xfc21, 0xfc22, 0xfc23)}
    st['gc'][hex(ML.GC_STORY)] = r.randrange(4); st['gc'][hex(ML.GC_STORY_LOADED)] = r.randrange(4)
    st['gc'][hex(ML.GC_STORY_MAX)] = r.randrange(4)
    st['control'] = r.randrange(5)
    st['trig'] = [[r.randrange(0x20), r.randrange(40)] for _ in range(r.randint(0, 5))]
    for i in range(r.randint(0, 3)):
        root = r.randrange(len(st['events']))
        st['pre'].append([root, 3, 0, root, 1, 1, 5])
    st['const'] = bytes(r.getrandbits(8) for _ in range(FC_CONST_LEN)).hex()
    c = bytearray.fromhex(st['const'])
    c[0x89:0x8b] = _s16b(0); c[0x8b:0x8d] = _s16b(9999); c[0x27] = r.randrange(8); c[0x28] = r.randrange(8)
    c[S.TIMER_MAX:S.TIMER_MAX + 4] = _s32b(st['timer_max'])
    st['const'] = c.hex()
    return st


def _reload_install(o, st):
    _install(o, st)
    F, A = o.F, o.A
    const = bytes.fromhex(st['const'])
    ca = o.r64(F + 0xfbc0); o.write(ca, const)
    for k, v in st['bytes'].items():
        o.w8(F + int(k, 16), v)
    o.w32(F + S.MODE, st['prev_mode']); o.w32(F + S.NEXT_MODE, st['mode'])
    for k, v in enumerate(st['mc']):
        o.w32(F + ML.MAP_CHANGE + 4 * k, v)
    for t, p in st['trig']:
        o.call(FN + '10AddTriggerEii', F, t, p)
    n_map = st['n_map']
    commons = st['events'][n_map:]
    nc = len(commons)
    o.w32(F + 0xf3f8, nc)
    hp, sp, cp = o.alloc(8 * max(nc, 1)), o.alloc(8 * max(nc, 1)), o.alloc(4 * max(nc, 1))
    for i in range(nc):
        o.w64(hp + 8 * i, o.r64(o.r64(F + 0xf3e0) + 8 * (n_map + i)))
        o.w64(sp + 8 * i, o.r64(o.r64(F + 0xf3f0) + 8 * (n_map + i)))
        o.w32(cp + 4 * i, len(commons[i]['scripts']))
    o.w64(F + 0xf408, hp); o.w64(F + 0xf410, sp); o.w64(F + 0xf400, cp)
    pl = F + S.CHARAS + (len(st['charas'])) * S.CHARA_SIZE
    o.w32(pl, PLAYER_ID); o.w32(pl + 0x50, 1)
    o.w64(F + 0x9a68, pl)
    buf = bytes.fromhex(st['file']) if st['file'] else None
    ba = o.alloc(len(buf) + 16) if buf else 0
    if buf:
        o.write(ba, buf)
    o.retval['_ZN9GameClass24ReadBuffPackAndHeaderMapEi'] = ba
    o.retval['_ZN9GameClass19GetControlMemberPosEv'] = st['control']
    touch = o.alloc(0x800)
    o.retval['_Z12GetTouchInfov'] = touch
    o.w64(F + 0xfbd8, 0)
    anim = o.alloc(64)
    o.w32(anim, 2)
    o.w64(A + 0x4de70, anim)
    _libc(o)
    return pl


def _read_tables(o, n_total):
    F = o.F
    hdr, scr, cnt = o.r64(F + 0xf3e0), o.r64(F + 0xf3f0), o.r64(F + 0xf3e8)
    wt, stk, sc = o.r64(F + 0xf3d0), o.r64(F + 0xf418), o.r64(F + 0xf420)
    out = {'headers': [], 'scripts': [], 'counts': [], 'waits': [], 'slots': []}
    for i in range(n_total):
        out['headers'].append(o.read(o.r64(hdr + 8 * i), 0x40).hex())
        n = o.r32(cnt + 4 * i)
        ptrs = o.r64(scr + 8 * i)
        out['scripts'].append(n)
        out['counts'].append(o.r32(sc + 4 * i))
        w = o.r64(wt + 8 * i)
        out['waits'].append([o.r32(w + 4 * k, True) for k in range(3)])
        slots = o.r64(stk + 8 * i)
        out['slots'].append([[o.r32(o.r64(slots + 8 * j) + 4 * k, True) for k in range(7)] for j in range(S.STACK_DEPTH)])
    return out


def _fc_words(buf, ptrs):
    out = {}
    skip = set()
    for off in ptrs:
        skip |= {off, off + 4}
    for lo, hi in PRESENTATION:
        skip |= set(range(lo, hi, 4))
    for off in range(0, FC_SIZE, 4):
        if off in skip:
            continue
        v = struct.unpack_from('<I', buf, off)[0]
        if v:
            out[hex(off)] = v
    return out


def arm_reload(o, st):
    o.native = RELOAD_NATIVE + tuple(k for k in o.syms if k.startswith('_ZN11StringArray'))
    try:
        _reload_install(o, st)
        F = o.F
        calls, prints = [], 0
        for sym in ('10UpdateModeEv', '8ModeInitEv'):
            o.call(FN + sym, F, max_ins=MAX_INS)
            calls += list(o.calls)
            prints += sum(1 for n, _ in o.calls if '_sprintf' in n)
    finally:
        o.native = NATIVE
    hooks = []
    for name, a in calls:
        if name not in RELOAD_HOOKS:
            continue
        label = RELOAD_HOOKS[name]
        s32 = o.s32
        if label == 'FieldClass::InitPlayer':
            hooks.append([label, s32(a[1]), s32(a[2]), s32(a[3]), s32(a[4])])
        elif label == 'FieldClass::LoadCharaImage':
            hooks.append([label, o.r32(a[1], True) if a[1] else None, s32(a[2]), s32(a[3])])
        elif label == 'FieldClass::InitEventDataOfChara':
            hooks.append([label, S.buff_word(o.read(a[1], 2), 0)])
        elif label in ('FieldClass::SetControlMember', 'GameClass::ReadBuffPackAndHeaderMap',
                       'FieldClass::ResetSystemMenuButtonState'):
            hooks.append([label, s32(a[1])])
        elif label == 'FieldClass::LoadChipAttribute':
            hooks.append([label, s32(a[2]), s32(a[3])])
        elif label == 'FieldClass::SetPaletteChange':
            hooks.append([label, s32(a[1]), s32(a[2]), s32(a[3]), s32(a[4])])
        else:
            hooks.append([label])
    fc = o.read(F, FC_SIZE)
    n_map = o.r32(F + 0xf3d8)
    loaded = st['file'] is not None and o.r32(F + ML.CUR_MAP) == (st['mc'][0] & 0xFFFFFFFF) and \
        any(h[0] == 'FieldClass::LoadMapInfo' for h in hooks)
    tables = _read_tables(o, n_map + o.r32(F + 0xf3f8)) if loaded else None
    n = o.r32(F + S.TRIG_COUNT)
    return {'fc': _fc_words(fc, RELOAD_PTRS), 'tables': tables,
            'trig': [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(min(n, 32))],
            'gc': {hex(k): o.r32(o.A + k) for k in (ML.GC_STORY, ML.GC_STORY_LOADED, ML.GC_STORY_MAX)},
            'hooks': hooks, 'prints': prints, 'null': len(o.null_hits)}


def model_reload(st):
    sched, _ = build(st)
    m = sched.m
    const = bytes.fromhex(st['const'])
    for k, v in st['bytes'].items():
        m.fc[int(k, 16)] = v
    m.w32(S.MODE, st['prev_mode']); m.w32(S.NEXT_MODE, st['mode'])
    for k, v in enumerate(st['mc']):
        m.w32(ML.MAP_CHANGE + 4 * k, v)
    for t, p in st['trig']:
        sched.add_trigger(t, p)
    _sync_trig_mem(sched)
    pl = S.CHARAS + len(st['charas']) * S.CHARA_SIZE
    m.w32(pl, PLAYER_ID); m.w32(pl + 0x50, 1)
    buf = bytes.fromhex(st['file']) if st['file'] else None
    hooks = []
    from ffd.field import flow_ops as FLo
    ML.update_mode(m, const, hooks, FLo.get_color)
    commons = sched.events[st['n_map']:]
    loaded = ML.mode_init(m, m.gc, const, read_map=lambda mid: buf, commons=commons,
                          control_pos=st['control'], player=pl, hooks=hooks)
    # the stale tables of the previous map stay in memory but are no longer reachable
    for off in (0xf3d8,):
        pass
    tables = None
    if loaded is not None:
        n = len(loaded.events)
        tables = {'headers': [e.header.hex() for e in loaded.events],
                  'scripts': [len(e.scripts) for e in loaded.events], 'counts': [0] * n,
                  'waits': [[i, 0, 0] for i in range(n)],
                  'slots': [[[0] * 7 for _ in range(S.STACK_DEPTH)] for _ in range(n)]}
    fc = _fc_words(bytes(m.fc), RELOAD_PTRS)
    n = S._s32(m.r32(S.TRIG_COUNT))
    return {'fc': fc, 'tables': tables,
            'trig': [[S._s32(m.r32(S.TRIG_BASE + 8 * k)), S._s32(m.r32(S.TRIG_BASE + 8 * k + 4))] for k in range(min(max(n, 0), 32))],
            'gc': {hex(k): m.gc.get(k, 0) & 0xFFFFFFFF for k in (ML.GC_STORY, ML.GC_STORY_LOADED, ML.GC_STORY_MAX)},
            'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0}



# ================================================================== family mapinfo ====
# FieldClass::LoadMapInfo(buffer, 0) on a synthetic map header (every RomRead* reader,
# LoadEncountData, GetColor native; LoadChipImage / LoadFar / LoadBGLayerAnime recorded).
# The whole FieldClass is pre-filled with a byte pattern, so any write the model misses shows.
from ffd.field import map_header as MH  # noqa: E402

MAPINFO_NATIVE = FO.NATIVE + ('_ZN10FieldClass11LoadMapInfoEPci', '_ZN10FieldClass15LoadEncountDataEPcii',
                              '_ZN9GameClass8GetColorEiiii', '_Z13GetBuffToWordPci') + tuple(
    '_ZN9GameClass' + n for n in ('10SetRomReadEPci', '11GetRomPointEv', '11RomReadByteEv', '11RomReadSkipEi',
                                  '12CloseRomReadEv', '12RomReadUByteEv', '13RomReadIntBigEv',
                                  '14RomReadBooleanEv', '15RomReadShortBigEv', '7RomReadEPvii'))
MAPINFO_HOOKS = {'_ZN10FieldClass13LoadChipImageEiii': ('FieldClass::LoadChipImage', 3),
                 '_ZN10FieldClass7LoadFarEii': ('FieldClass::LoadFar', 2),
                 '_ZN10FieldClass16LoadBGLayerAnimeEii': ('FieldClass::LoadBGLayerAnime', 2)}
FILL = 0x5b


def gen_mapinfo(r):
    W, H = r.choice((1, 2, 3, 5, 8)), r.choice((1, 2, 4, 6))
    b = bytearray([r.getrandbits(8), r.choice((0, 1, 2))])
    b += _s16b(r.randrange(-3, 400)) + _s16b(W) + _s16b(H) + _s16b(r.randrange(300))
    b += r.getrandbits(32).to_bytes(4, 'big')
    b += bytes(r.getrandbits(8) for _ in range(7))
    n = r.choice((0, 1, 1, 2, 3))
    b.append(n)
    heads = []
    for _ in range(n):
        h = [r.choice((0, 1, 1, 3)), r.choice((0, 1)), r.choice((0, 2)), r.getrandbits(8), r.getrandbits(8),
             r.choice((0, 1)), r.choice((0, 1))]
        heads.append(h)
        b += bytes(h)
    for h in heads:
        if h[0]:
            b += bytes(r.getrandbits(8) for _ in range(W * H * 2))
            if h[2]:
                b += bytes(r.getrandbits(8) for _ in range(W * H))
            if h[1]:
                b += bytes(r.getrandbits(8) for _ in range(W * H))
    b += bytes([r.randrange(3)]) + _s16b(r.randrange(-1, 9)) + _s16b(r.randrange(-1, 9)) + bytes([r.randrange(4)])
    b += bytes([r.choice((0xff, 3, 0x80)), r.getrandbits(8), r.choice((0xff, 7)), r.getrandbits(8)])
    b += bytes([r.choice((0, 1)), r.getrandbits(8), r.getrandbits(8)])
    b += bytes([r.choice((0, 1)), r.getrandbits(8), r.getrandbits(8)]) + _s16b(r.randrange(-5, 99)) + \
        _s16b(r.randrange(-5, 99))
    b += bytes([r.getrandbits(8), r.choice((0, 1, 5)), r.choice((0, 1)), r.choice((0, 1))])
    na = r.choice((0, 1, 2, 4))
    b.append(na)
    for _ in range(na):
        b += _s16b(r.choice((r.randrange(100), 0x8123))) + bytes([r.getrandbits(8), r.randrange(12), r.randrange(12),
                                                                  r.randrange(0, 10), r.randrange(0, 10)])
    b += bytes(r.getrandbits(8) for _ in range(r.randrange(4)))
    return {'family': 'mapinfo', 'buf': bytes(b).hex()}


def arm_mapinfo(o, st):
    o.setup()
    F = o.F
    o.write(F, bytes([FILL]) * FC_SIZE)
    o.native = MAPINFO_NATIVE
    _libc(o)
    buf = bytes.fromhex(st['buf'])
    a = o.alloc(len(buf) + 64); o.write(a, buf)
    try:
        o.call('_ZN10FieldClass11LoadMapInfoEPci', F, a, 0, max_ins=MAX_INS)
    finally:
        o.native = FO.NATIVE
    fc = o.read(F, FC_SIZE)
    changed = {}
    ptrs = {0xdc40 + k for k in range(8)} | {0xac8 + k for k in range(8)}
    for off in range(FC_SIZE):
        if fc[off] != FILL and off not in ptrs:
            changed[hex(off)] = fc[off]
    n, W, H = o.r32(F + 0xdc38, True), o.r32(F + 0xdc18, True), o.r32(F + 0xdc1c, True)
    layers = []
    lt = o.r64(F + 0xdc40)
    for k in range(max(n, 0)):
        L = lt + 0x28 * k
        rec = {'bytes': list(o.read(L, 5)), 'w8': o.r32(L + 8), 'wc': o.r32(L + 0xc)}
        for name, off, size in (('tile', 0x10, 2), ('second', 0x18, 1), ('attr', 0x20, 1)):
            p = o.r64(L + off)
            rec[name] = o.read(p, W * H * size).hex() if rec['bytes'][0] and p and ((name == 'tile') or
                                                                                       (name == 'second' and rec['bytes'][1]) or
                                                                                       (name == 'attr' and rec['bytes'][2])) else None
        layers.append(rec)
    na = o.r32(F + 0xac0, True)
    ar = o.r64(F + 0xac8)
    areas = [[o.r32(ar + 24 * k + 4 * j, True) for j in range(6)] for k in range(max(na, 0))]
    hooks = [[MAPINFO_HOOKS[nm][0]] + [o.s32(x) for x in a_[1:1 + MAPINFO_HOOKS[nm][1]]]
             for nm, a_ in o.calls if nm in MAPINFO_HOOKS]
    return {'fc': changed, 'layers': layers, 'areas': areas, 'hooks': hooks,
            'rom': [o.r64(o.A + 0x34448), o.r32(o.A + 0x34450, True)], 'null': len(o.null_hits)}


def model_mapinfo(st):
    res = MH.load_map_info(bytes.fromhex(st['buf']))
    fc = {}
    for off, v in res['words'].items():
        for k, x in enumerate(struct.pack('<I', v & 0xFFFFFFFF)):
            fc[off + k] = x
    for off, v in res['bytes'].items():
        fc[off] = v
    changed = {hex(off): v for off, v in sorted(fc.items()) if v != FILL}
    layers = []
    for L in res['layers']:
        layers.append({'bytes': [L['tiles'], L['second'], L['attr'], L['wrap_x'], L['wrap_y']],
                       'w8': L['w8'], 'wc': L['wc'],
                       'tile': L['tile_data'].hex() if L['tile_data'] is not None else None,
                       'second': L['second_data'].hex() if L['second_data'] is not None else None,
                       'attr': L['attr_data'].hex() if L['attr_data'] is not None else None})
    hooks = [list(h) for h in res['hooks']]
    return {'fc': changed, 'layers': layers, 'areas': res['areas'], 'hooks': hooks, 'rom': [0, -1], 'null': 0}



# ================================================================== family select ====
# FieldClass::SelectedEvent(player) on a synthetic map grid (layers with tile words, attribute
# planes and wrap flags; chip flags; the .so tables s_MoveDirToMoves and
# s_AttributeEffectToFlags replaced by synthetic ones), map events with appear blocks, charas;
# GetAfterPosition stubbed (per chara, as input).
from ffd.field import select as SEL  # noqa: E402

SELECT_NATIVE = NATIVE + (FN + '13SelectedEventEPi', FN + '28GetAppearEventDataOfPositionEiii',
                          FN + '15IsSelectedEventEPii')
EFFECT_SYM = FN + '24s_AttributeEffectToFlagsE'
AFTER_SYM = FN + '16GetAfterPositionEPi'


def gen_select(r):
    st = gen(r)
    st['family'] = 'select'
    W, H = r.choice((3, 4, 6)), r.choice((3, 4, 6))
    n_l = r.choice((1, 1, 2))
    st['grid'] = {'w': W, 'h': H, 'layers': [
        {'tiles': r.choice((0, 1, 1)), 'attr': r.choice((0, 1)), 'wrap_x': r.choice((0, 1)), 'wrap_y': r.choice((0, 1)),
         'tile_words': [r.choice((0, 1, 2, 0x100, 0x101)) for _ in range(W * H)],
         'attr_bytes': [r.choice((0, 0, 1, 2, r.randrange(19))) for _ in range(W * H)]} for _ in range(n_l)]}
    st['chips'] = {f'{a},{c}': r.choice((0, 0x20, 0x21, 1, 0x60)) for a in (0, 1) for c in (0, 1, 2)}
    st['effects'] = [r.choice((0, 0, 0x20, 1, 4, 0x24)) for _ in range(19)]
    st['dirs'] = [r.choice((-1, 0, 1)) for _ in range(16)]
    evs = st['events'][:st['n_map']]
    for e in evs:                                           # put events near the player
        h = bytearray.fromhex(e['header'])
        h[2], h[3], h[4], h[5] = r.randrange(W), r.randrange(H), r.choice((1, 1, 2)), r.choice((1, 1, 2))
        h[0x2e] = r.choice((0, 0, 1, 0x10))
        e['header'] = h.hex()
    ids = [S.buff_word(bytes.fromhex(e['header']), 0) for e in evs]
    st['charas'] = []
    for e in evs:
        h = bytes.fromhex(e['header'])
        if h[7] == 0 and r.random() < 0.9:
            st['charas'].append({'id': S.buff_word(h, 0), 'flags': r.choice((0, 1, 0x101, 0x4001)),
                                 'x': r.randrange(W), 'y': r.randrange(H), 'face': r.randrange(4), 'old': 9})
    st['after'] = {str(i): r.randrange(W) | r.randrange(H) << 8 | r.choice((0, 0, 1)) << 20 for i in ids}
    st['player'] = {'layer': r.choice((0, 0, 1, -1, 2)), 'x': r.randrange(-1, W + 1), 'y': r.randrange(-1, H + 1),
                    'facing': r.randrange(8)}
    if evs and r.random() < 0.7:                          # face an event on purpose
        e = bytes.fromhex(r.choice(evs)['header'])
        if e[7] == 0:
            pos = st['after'][str(S.buff_word(e, 0))]
            tl, tx, ty = pos >> 20 & 0xf, pos & 0xff, pos >> 8 & 0xff
        else:
            tl, tx, ty = e[0x2e] & 0xf, e[2], e[3]
        d = r.randrange(8)
        st['player'].update(layer=tl, facing=d, x=tx - st['dirs'][d], y=ty - st['dirs'][8 + d])
        for c in st['charas']:
            if r.random() < 0.5:
                c['flags'] |= 1
    return st


def _grid(st):
    g = st['grid']
    chips = {tuple(int(v) for v in k.split(',')): f for k, f in st['chips'].items()}
    return SEL.MapGrid(g['w'], g['h'], g['layers'], chips, st['effects'])


def arm_select(o, st):
    o.native = SELECT_NATIVE
    try:
        _install(o, st)
        F = o.F
        g = st['grid']
        W, H = g['w'], g['h']
        o.w32(F + ER.MAP_W, W); o.w32(F + ER.MAP_H, H); o.w32(F + ER.N_LAYERS, len(g['layers']))
        lt = o.alloc(0x28 * len(g['layers']))
        for k, L in enumerate(g['layers']):
            a = lt + 0x28 * k
            o.w8(a, L['tiles']); o.w8(a + 2, L['attr']); o.w8(a + 3, L['wrap_x']); o.w8(a + 4, L['wrap_y'])
            tw = o.alloc(2 * W * H); ab = o.alloc(W * H)
            o.write(tw, b''.join(v.to_bytes(2, 'little') for v in L['tile_words'])); o.write(ab, bytes(L['attr_bytes']))
            o.w64(a + 0x10, tw); o.w64(a + 0x20, ab)
        o.w64(F + 0xdc40, lt)
        sets = o.alloc(16)
        for sidx in (0, 1):
            rows = o.alloc(8 * 256)
            for c in range(256):
                rec = o.alloc(16)
                o.w32(rec + 8, st['chips'].get(f'{sidx},{c}', 0))
                o.w64(rows + 8 * c, rec)
            o.w64(sets + 8 * sidx, rows)
        o.w64(F + 0xdaf0, sets)
        for k, v in enumerate(st['effects']):
            o.w32(o.syms[EFFECT_SYM] + 4 * k, v)
        for k, v in enumerate(st['dirs']):
            o.w32(o.syms[DIRS_SYM] + 4 * k, v)
        for k in range(S.N_CHARAS):
            o.w32(F + S.CHARAS + k * S.CHARA_SIZE, -1)
        for k, c in enumerate(st['charas']):
            a = F + S.CHARAS + k * S.CHARA_SIZE
            o.w32(a, c['id']); o.w32(a + S.CH_FLAGS, c['flags']); o.w32(a + 0xc, c['x']); o.w32(a + 0x10, c['y'])
            o.w32(a + 0x60, c['face']); o.w32(a + 0x64, c['old'])
        pl = o.alloc(0x100)
        p = st['player']
        o.w32(pl + 8, p['layer']); o.w32(pl + 0xc, p['x']); o.w32(pl + 0x10, p['y']); o.w32(pl + 0x5c, p['facing'])

        def after(args):
            ptr = args[1]
            if not ptr:
                return st['after'].get('null', 0)
            return st['after'].get(str(o.r32(ptr, True)), 0)
        o.retval[AFTER_SYM] = after
        o.call(FN + '13SelectedEventEPi', F, pl, max_ins=MAX_INS)
        calls = list(o.calls)
    finally:
        o.native = NATIVE
    F = o.F
    n = o.r32(F + S.TRIG_COUNT)
    hooks = []
    for nm, a in calls:
        if nm == AFTER_SYM:
            hooks.append(['FieldClass::GetAfterPosition', o.r32(a[1], True) if a[1] else None])
        elif nm == '_ZN9GameClass11GetItemDataEi':
            hooks.append(['GameClass::GetItemData', o.s32(a[1])])
    return {'trig': [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(n)],
            'faces': [[o.r32(F + S.CHARAS + k * S.CHARA_SIZE + 0x60, True), o.r32(F + S.CHARAS + k * S.CHARA_SIZE + 0x64, True)]
                      for k in range(len(st['charas']))],
            'hooks': hooks, 'prints': sum(1 for nm, _ in calls if '_sprintf' in nm), 'null': len(o.null_hits)}


def model_select(st):
    st2 = dict(st, charas=[])
    sched, _ = build(st2)
    m = sched.m
    for k in range(S.N_CHARAS):
        m.w32(S.CHARAS + k * S.CHARA_SIZE, 0xffffffff)
    for k, c in enumerate(st['charas']):
        a = S.CHARAS + k * S.CHARA_SIZE
        m.w32(a, c['id']); m.w32(a + S.CH_FLAGS, c['flags']); m.w32(a + 0xc, c['x']); m.w32(a + 0x10, c['y'])
        m.w32(a + 0x60, c['face']); m.w32(a + 0x64, c['old'])
    pl = 0x8000                                         # a scratch chara for the player
    p = st['player']
    m.w32(pl + 8, p['layer']); m.w32(pl + 0xc, p['x']); m.w32(pl + 0x10, p['y']); m.w32(pl + 0x5c, p['facing'])
    after = lambda eid: st['after'].get('null', 0) if eid is None else st['after'].get(str(eid), 0)  # noqa: E731
    SEL.selected_event(sched, _grid(st), st['dirs'], pl, after, sched.hooks)
    hooks = [list(h) for h in sched.hooks]
    return {'trig': [list(t) for t in sched.triggers],
            'faces': [[S._s32(m.r32(S.CHARAS + k * S.CHARA_SIZE + 0x60)), S._s32(m.r32(S.CHARAS + k * S.CHARA_SIZE + 0x64))]
                      for k in range(len(st['charas']))],
            'hooks': hooks, 'prints': m.prints, 'null': 0}



def retail_headers(argv):
    """LoadMapInfo natively on every retail map header vs the model (your files; nothing
    exported).  ``--start`` / ``--count`` page through the maps."""
    ap = argparse.ArgumentParser()
    ap.add_argument('--obb', default=None)
    ap.add_argument('--start', type=int, default=0)
    ap.add_argument('--count', type=int, default=100000)
    a = ap.parse_args(argv)
    from ffd.android_export.ffsmith_bake import _FolderFiles, iter_android_maps
    import handover_oracle as HOR
    o = EventOracle()
    ok = bad = k = 0
    for g, _p, mid, raw in iter_android_maps(_FolderFiles(a.obb or os.path.dirname(HOR.RETAIL_FORM))):
        k += 1
        if k <= a.start or k > a.start + a.count:
            continue
        st = {'buf': bytes(raw[4:]).hex()}
        d = _diff(arm_mapinfo(o, st), model_mapinfo(st))
        if d:
            bad += 1
            print(f'map {mid} group {g}:', d[:3])
        else:
            ok += 1
    print(f'{ok + bad} retail map headers: {ok} match, {bad} differ')
    return 1 if bad else 0



# ================================================================== family scene ====
# SceneMain frames through the pause modes (menu / connect / scene) with ModeMenuPause,
# ModeConnectPause, ModeScenePause, UpdateMode, SetFlag native; the menus, save scene,
# message, sound, connect, mini-map and main / init / battle / end modes stubbed.
from ffd.field import modes as MD  # noqa: E402

SCENE_NATIVE = NATIVE + (FN + '9SceneMainEv', FN + '13ModeMenuPauseEv', FN + '16ModeConnectPauseEv',
                         FN + '14ModeScenePauseEv', FN + '11SetNextModeEi', '_ZN10FieldClass7SetFlagEiib')
SCENE_HOOKS = {'_ZN9MenuClass8MenuInitEib': ('MenuClass::MenuInit', 1),
               '_ZN9MenuClass8MenuFuncEv': ('MenuClass::MenuFunc', 0),
               '_ZN9GameClass14StartSaveSceneEi': ('GameClass::StartSaveScene', 1),
               FN + '16SetControlMemberEi': ('FieldClass::SetControlMember', 1),
               FN + '11MoveConnectEv': ('FieldClass::MoveConnect', 0),
               FN + '11MoveMessageEv': ('FieldClass::MoveMessage', 0),
               '_ZN14SoundCtrlClass9IsPlayBGMEv': ('SoundCtrlClass::IsPlayBGM', 0),
               FN + '13UpdateSoftkeyEv': ('FieldClass::UpdateSoftkey', 0),
               FN + '14ReleaseMiniMapEv': ('FieldClass::ReleaseMiniMap', 0),
               FN + '11LoadMiniMapEv': ('FieldClass::LoadMiniMap', 0),
               FN + '10MovePlayerEv': ('FieldClass::MovePlayer', 0)}
MENU_TABLE = 0x318d04


def gen_scene(r):
    st = {'family': 'scene'}
    start = r.choice((0x30000, 0x30001, 0x30002, 0x30003, 0x30004, 0x30005, 0x30006, 0x30007, 0x30100,
                      0x50000, 0x60000, 0x60001, 0x60100, 0x61000, 0x31000, 0x51000))
    st['mode'] = 0x20000                                    # (main_wait would read the event stacks)
    st['next'] = start
    if r.random() < 0.3:                                   # already inside the pause
        st['mode'] = start
        st['prev'] = r.choice((0x60000, 0x60001, 0x20000, 0x30000))
        if start in (0x60100, 0x61000) and r.random() < 0.7:
            st['prev'] = r.choice((0x60000, 0x60001))
    else:
        st['prev'] = 0
    st['fc'] = {hex(0xc38): r.choice((0, 1, 2)), hex(0xc3c): r.choice((0, 5, 6, 7, 9)),
                hex(0xc44): r.choice((0, 1, 3)), hex(0xaf0): r.choice((0, 1, 2)), hex(0xaf4): r.choice((0, 1, 2)),
                hex(0xfbb0): r.choice((0xb, 0xb, 3)), hex(0xfca8): r.choice((0, 0x93, 0x94, 0x95, 200)),
                hex(0xc24): r.randrange(50), hex(0xc30): r.randrange(50), hex(0xc4c): r.randrange(9),
                hex(0xfba8): r.getrandbits(16)}
    st['c40'] = r.choice((0, 1))
    st['trig'] = [[r.randrange(0x20), r.randrange(9)] for _ in range(r.choice((0, 0, 2, 31, 32)))]
    st['const'] = [r.randrange(64) for _ in range(0x30)]
    st['menu_table'] = [r.randrange(20) for _ in range(5)]
    st['control'] = r.randrange(5)
    st['frames'] = [{'menu_done': r.random() < 0.4, 'message_active': r.random() < 0.5,
                     'bgm_playing': r.random() < 0.5, 'connect_busy': r.random() < 0.5}
                    for _ in range(r.randint(3, 14))]
    return st


def gen_end(r):
    """The field end (family 15) through SceneMain with ``FieldClass::ModeEnd`` native."""
    st = gen_scene(r)
    st['family'] = 'end'
    start = r.choice((0x100000, 0x100002, 0x100003, 0x101000))
    st['mode'], st['next'] = 0x20000, start
    st['prev'] = 0
    if r.random() < 0.5 or start == 0x101000:             # already inside the end mode
        st['mode'] = start
        st['prev'] = r.choice((0x100000, 0x100001, 0x100002, 0x100003))   # the wipe table has 4
    return st


END_NATIVE = (FN + '7ModeEndEv',)
END_HOOKS = {'_ZN9GameClass7SetWipeEiii': ('GameClass::SetWipe', 3)}


def arm_end(o, st):
    return arm_scene(o, st, end=True)


def model_end(st):
    return model_scene(st, end=True)


def arm_scene(o, st, end=False):
    o.setup()
    F, A = o.F, o.A
    for k, v in st['fc'].items():
        o.w32(F + int(k, 16), v)
    o.w8(F + 0xc40, st['c40'])
    o.w32(F + S.MODE, st['mode']); o.w32(F + S.NEXT_MODE, st['next']); o.w32(F + S.PREV_MODE, st['prev'])
    const = bytearray(FC_CONST_LEN); const[:len(st['const'])] = bytes(st['const'])
    ca = o.alloc(FC_CONST_LEN); o.write(ca, bytes(const)); o.w64(F + 0xfbc0, ca); o.w64(A + 0x44c90, ca)
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    for k, v in enumerate(st['menu_table']):
        o.w32(MENU_TABLE + 4 * k, v)
    o.w64(F + 0xfbd8, 0)
    o.retval['_ZN9GameClass19GetControlMemberPosEv'] = st['control']
    o.native = SCENE_NATIVE + (END_NATIVE if end else ())
    table = dict(SCENE_HOOKS, **(END_HOOKS if end else {}))
    frames, hooks, prints = [], [], 0
    try:
        for fr in st['frames']:
            o.retval['_ZN9MenuClass8MenuFuncEv'] = int(fr['menu_done'])
            o.retval[FN + '15IsMessageActiveEv'] = int(fr['message_active'])
            o.retval['_ZN14SoundCtrlClass9IsPlayBGMEv'] = int(fr['bgm_playing'])
            o.retval[FN + '11MoveConnectEv'] = int(fr['connect_busy'])
            o.call(FN + '9SceneMainEv', F, max_ins=MAX_INS)
            for nm, a in o.calls:
                if nm in table:
                    label, k = table[nm]
                    hooks.append([label] + [o.s32(x) for x in a[1:1 + k]])
            prints += sum(1 for nm, _ in o.calls if '_sprintf' in nm)
            frames.append(_scene_snap(lambda off: o.r32(F + off), lambda off: o.r8(F + off)))
    finally:
        o.native = NATIVE
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits)}


SCENE_WORDS = (S.MODE, S.PREV_MODE, S.NEXT_MODE, S.MODE_COUNT, S.MODE_PARAM, S.NEXT_PARAM, 0xc30, 0xc34, 0xc38,
               0xc3c, 0xc44, 0xc48, 0xc4c, 0xaf0, 0xfca8, 0xfba8, 0xfbac)


def _scene_snap(r32, r8):
    n = r32(S.TRIG_COUNT)
    return {'w': {hex(off): r32(off) for off in SCENE_WORDS}, 'c40': r8(0xc40),
            'flags0': [r32(VM.FLAG_BASE[0][0] + 4 * k) for k in range(4)],
            'vars0': [r32(VM.VAR_BASE[0][0] + 4 * k) for k in range(64)],
            'trig': [[S._s32(r32(S.TRIG_BASE + 8 * k)), S._s32(r32(S.TRIG_BASE + 8 * k + 4))] for k in range(min(n, 32))]}


def model_scene(st, end=False):
    m = VM.FieldMem()
    for k, v in st['fc'].items():
        m.w32(int(k, 16), v)
    m.fc[0xc40] = st['c40']
    m.w32(S.MODE, st['mode']); m.w32(S.NEXT_MODE, st['next']); m.w32(S.PREV_MODE, st['prev'])
    for t, p in st['trig']:
        n = m.r32(S.TRIG_COUNT)
        m.w32(S.TRIG_BASE + 8 * n, t); m.w32(S.TRIG_BASE + 8 * n + 4, p); m.w32(S.TRIG_COUNT, n + 1)
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'][:S.TRIG_MAX])
    const = bytes(st['const']) + bytes(FC_CONST_LEN - len(st['const']))
    hooks, frames = [], []
    for fr in st['frames']:
        env = MD.Env(control_pos=st['control'], menu_table=st['menu_table'], **fr)
        sched.hooks = hooks
        sched.world.message_select = False
        MD.scene_main(sched, const, env, hooks, main=lambda: mode_main(sched),
                      end=(lambda: MD.mode_end(m, hooks)) if end else None)
        frames.append(_scene_snap(lambda off: m.r32(off), lambda off: m.fc[off]))
    return {'frames': frames, 'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0}


# ================================================================== family calls ====
# Engine-called commons on top of the sched family: before a frame's pass the engine calls
# GetResultCommonEvent / CheckResultCommonEvent / ExecuteCommonEvent / CallCommonEvent /
# IsSaveEnabled / IsDiseaseDamageEnabled / CallItemEvent / GetPassFlagsOfControl. The two
# pointers to field_constant.dat (FC+0xfbc0, GameClass+0x44c90 — one buffer in the game) get
# separate synthetic buffers so each read is pinned to the pointer it goes through.
CALL_KINDS = ('result', 'check', 'execute', 'call', 'save', 'disease', 'item', 'pass', None)
CALL_SYM = {'result': FN + '20GetResultCommonEventEi', 'check': FN + '22CheckResultCommonEventEi',
            'execute': FN + '18ExecuteCommonEventEi', 'call': FN + '15CallCommonEventEi',
            'save': FN + '13IsSaveEnabledEv', 'disease': FN + '22IsDiseaseDamageEnabledEv',
            'item': FN + '13CallItemEventEi', 'pass': FN + '21GetPassFlagsOfControlEPii'}
PASS_KEYS = (0x20004, 0x80100, 0x10010, 0x40040)
CALLS_NATIVE = NATIVE + tuple(CALL_SYM.values())


def gen_calls(r):
    while True:
        st = gen(r)
        n_com = len(st['events']) - st['n_map']
        if n_com:
            break
    st['family'] = 'calls'
    st['k'] = {str(k): r.randrange(n_com) for k in (0x17, 0x18, 0x1d, 0x21)}
    st['k']['35'] = r.randrange(64)                        # 0x23: the "item used" flag
    st['k']['37'] = r.randrange(64)                        # 0x25: first per-item flag
    for fr in st['frames']:
        kind = r.choice(CALL_KINDS)
        fr['call'] = None if kind is None else [kind, 0x100 + r.randrange(n_com) if kind in
                                                ('result', 'check', 'execute', 'call') else r.randrange(64)]
        if kind == 'pass':                                 # dir, held keys, GetPassFlags result, chara l/x/y
            fr['call'][1] = r.choice((0, 0, 1, 2, 4, 8))
            fr['call'] += [r.sample(PASS_KEYS, r.choice((0, 1, 1, 2, 4))), r.getrandbits(8),
                           [r.randrange(4), r.randrange(64), r.randrange(64)]]
    return st


def _call_tables(st):
    fc = bytearray(FC_CONST_LEN)
    fc[S.TIMER_MAX:S.TIMER_MAX + 4] = _s32b(st['timer_max'])
    fc[0xc:0xe] = _s16b(0x100)
    const = bytearray(FC_CONST_LEN)
    for k, v in st['k'].items():
        const[int(k)] = v
    return bytes(fc), bytes(const)


def arm_calls(o, st):
    _install(o, st)
    F, A = o.F, o.A
    fc, const = _call_tables(st)
    fa = o.alloc(FC_CONST_LEN); o.write(fa, fc); o.w64(F + 0xfbc0, fa)
    ca = o.alloc(FC_CONST_LEN); o.write(ca, const); o.w64(A + 0x44c90, ca)
    frames, hooks, prints, rands, rets = [], [], 0, 0, []
    o.native = CALLS_NATIVE
    try:
        return _arm_calls_frames(o, st, frames, hooks, rets)
    finally:
        o.native = NATIVE


def _arm_calls_frames(o, st, frames, hooks, rets):
    F = o.F
    prints = rands = 0

    def run(sym, *args):
        nonlocal prints, rands
        v = o.call(sym, F, *args, max_ins=MAX_INS)
        if o.uc.reg_read(UC_PC) != RET_SENTINEL:
            raise S.Runaway(sym)
        hooks.extend(_hooks(o))
        prints += sum(1 for n, _ in o.calls if '_sprintf' in n)
        rands += sum(1 for n, _ in o.calls if n == '_Z7GetRandv')
        return v
    for fr in st['frames']:
        o.retval[FN + '15IsPlayerMoveEndEv'] = int(fr['move_end'])
        o.retval['_ZN9GameClass10KeyTriggerEi'] = int(fr['key_select'])
        o.retval['_ZN16PaletteCtrlClass15IsPaletteChangeEi'] = int(fr['palette_busy'])
        o.retval['_ZN14SoundCtrlClass9IsPlayBGMEv'] = int(fr['bgm_playing'])
        o.retval[FN + '17MoveMessageSelectEv'] = int(fr['message_select'])
        layer, x, y = fr['player']
        o.w32(o.player + 8, layer); o.w32(o.player + 0xc, x); o.w32(o.player + 0x10, y)
        if o.r32(F + S.NEXT_MODE) >> 16 != 2:
            frames.append({'stop': o.r32(F + S.NEXT_MODE)})
            break
        if fr['call']:
            kind, arg = fr['call'][:2]
            if kind == 'pass':
                held, raw, pos = fr['call'][2:]
                ch = o.alloc(0x40)
                for k, x in enumerate(pos):
                    o.w32(ch + 8 + 4 * k, x)
                o.retval['_ZN9GameClass8KeyStateEi'] = lambda a, held=held: int(a[1] in held)
                o.retval[FN + '12GetPassFlagsEPiiiii'] = \
                    lambda a, raw=raw: (hooks.append(['FieldClass::GetPassFlags'] + [o.s32(x) for x in a[2:5]] +
                                                     [o.s32(o.uc.reg_read(UC_ARM64_REG_X5))]), raw)[1]
                v = run(CALL_SYM[kind], ch, arg)
                o.retval.pop('_ZN9GameClass8KeyStateEi'); o.retval.pop(FN + '12GetPassFlagsEPiiiii')
            else:
                v = run(CALL_SYM[kind], arg) if kind not in ('save', 'disease') else run(CALL_SYM[kind])
            rets.append(v & 0xffffffff if kind == 'pass' else None if kind in ('execute', 'call', 'item') else
                        (v & 1 if kind in ('check', 'save', 'disease') else S._s32(v)))
            if o.r32(F + S.NEXT_MODE) >> 16 != 2:         # the call itself left the field
                frames.append({'stop': o.r32(F + S.NEXT_MODE), 'after_call': _snapshot(o, st, [])})
                break
        if o.r32(F + S.MODE) != o.r32(F + S.NEXT_MODE):
            run(FN + '10UpdateModeEv')
        for t, p in fr['inject']:
            o.call(FN + '10AddTriggerEii', F, t, p)
        run(FN + '15CheckRangeEventEv')
        run(FN + '9MoveEventEv')
        n = o.r32(F + S.TRIG_COUNT)
        trig = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(n)]
        run(FN + '11MoveTriggerEv')
        run(FN + '9MoveTimerEv')
        run(FN + '8ModeMainEv')
        frames.append(_snapshot(o, st, trig))
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits),
            'rand_used': rands, 'rets': rets}


def model_calls(st):
    sched, used = build(st)
    m = sched.m
    fc, const = _call_tables(st)
    frames, rets = [], []
    for fr in st['frames']:
        w = sched.world
        w.player = tuple(fr['player']); w.player_move_end = fr['move_end']; w.key_select = fr['key_select']
        w.palette_busy = fr['palette_busy']; w.bgm_playing = fr['bgm_playing']
        w.message_select = fr['message_select']
        if m.r32(S.NEXT_MODE) >> 16 != 2:
            frames.append({'stop': m.r32(S.NEXT_MODE)})
            break
        if fr['call']:
            kind, arg = fr['call'][:2]
            if kind == 'pass':
                held, raw, pos = fr['call'][2:]
                sched.hooks.append(['FieldClass::GetPassFlags'] + list(pos) + [arg or S.control_direction(held)])
            ret = {'pass': lambda: sched.pass_flags_of_control(raw, fc, const),'result': lambda: sched.run_common(arg), 'check': lambda: int(sched.check_result_common(arg)),
                   'execute': lambda: (sched.run_common(arg), None)[1],
                   'call': lambda: (sched.call_common(arg), None)[1],
                   'save': lambda: int(sched.is_save_enabled(fc, const)),
                   'disease': lambda: int(sched.is_disease_damage_enabled(fc, const)),
                   'item': lambda: sched.call_item_event(arg, fc, const)}[kind]()
            rets.append(ret)
            _sync_trig_mem(sched)
            if m.r32(S.NEXT_MODE) >> 16 != 2:
                frames.append({'stop': m.r32(S.NEXT_MODE), 'after_call': _msnap(sched, [])})
                break
        if m.r32(S.MODE) != m.r32(S.NEXT_MODE):
            update_mode(sched)
        for t, p in fr['inject']:
            sched.add_trigger(t, p)
        sched.check_range_event()
        sched.move_events()
        trig = [list(x) for x in sched.triggers]
        _sync_trig_mem(sched)
        sched.clear_triggers()
        m.w32(S.TRIG_COUNT, 0)
        sched.move_timer()
        mode_main(sched)
        frames.append(_msnap(sched, trig))
    return {'frames': frames, 'hooks': [list(h) for h in sched.hooks], 'prints': m.prints, 'null': 0,
            'rand_used': used[0], 'rets': rets}


# ================================================================== family frame ====
# Whole field frames: SceneMain → ModeMain → MoveMainProcess native (the event pass, the queue
# clear, the bank-5 countdowns, the map-name close, MoveTimer, the system-menu buttons with the
# save common run, the suspend save) on a sched world; charas / message / scroll / fade /
# effects / palette / widgets / drawing stubbed (MoveChara queues player_move_end on a
# frame whose step ends); touch and slide-pad input kept inert.
from ffd.field import frame as FR  # noqa: E402

FRAME_NATIVE = SCENE_NATIVE + CALLS_NATIVE + (
    FN + '15MoveMainProcessEv', FN + '18IsMovePlayerActiveEv', FN + '20CheckSyncEventActiveEv',
    FN + '19IsCharaActionActiveEPi', FN + '17IsCharaStateEventEPi', FN + '19IsMenuChangeEnabledEv',
    FN + '15IsPlayerMoveEndEv', FN + '20GetReferenceVariableEiii', FN + '17IsSaveMenuEnabledEv',
    FN + '26ResetSystemMenuButtonStateEib', FN + '12IsUpdateModeEv')
FRAME_HOOKS = dict(SCENE_HOOKS)
FRAME_HOOKS.update({FN + n: ('FieldClass::' + lab, 0) for n, lab in (
    ('9MoveCharaEv', 'MoveChara'), ('11MoveMessageEv', 'MoveMessage'), ('12MoveSentenceEv', 'MoveSentence'),
    ('9MoveShakeEv', 'MoveShake'), ('10MoveScrollEv', 'MoveScroll'), ('7MoveFarEv', 'MoveFar'),
    ('16MoveBGLayerAnimeEv', 'MoveBGLayerAnime'), ('9Set3DModeEP13MtxGraphics3D', 'Set3DMode'),
    ('8MoveFadeEv', 'MoveFade'), ('10MoveEffectEv', 'MoveEffect'), ('11MoveObliqueEv', 'MoveOblique'),
    ('11MoveMapZoomEv', 'MoveMapZoom'), ('11MoveMiniMapEv', 'MoveMiniMap'),
    ('16SyncScriptButtonEv', 'SyncScriptButton'), ('17MoveMessageSelectEv', 'MoveMessageSelect'))})
FRAME_HOOKS.update({'_ZN16PaletteCtrlClass11PaletteExecEv': ('PaletteCtrlClass::PaletteExec', 0),
                    '_ZN10MenuWidget6UpdateEv': ('MenuWidget::Update', 0),
                    '_ZN10MenuWidget16ResetSelectStateEv': ('MenuWidget::ResetSelectState', 0),
                    '_ZN9GameClass15SaveSuspendDataEv': ('GameClass::SaveSuspendData', 0)})
MAP_KEY, SELECT_KEY = 0xdf0174, 0x100020
FRAME_WORDS = (0xc38, 0xc3c, 0xc40, 0xc44, 0xc48, 0xc4c, 0xaf0, 0xaf4, 0x5b0, 0xdbb8, 0xdbbc, 0xdbc0,
               0xf8c4, 0xfbd0, 0xfbf8, 0xfc10, 0xfc14, 0xfc18, 0xfc1c, 0xdc30, 0xdc34, 0xfca8, 0xfbb0)


def gen_frame(r):
    while True:                                            # the save check needs its common
        st = gen(r)
        if len(st['events']) > st['n_map']:
            break
    st['family'] = 'frame'
    st['fc'][hex(S.MODE)] = r.choice((0x20000, 0x20000, 0x20000, 0x20100, 0x20101, 0x21000))
    st['fc'][hex(S.NEXT_MODE)] = r.choice((st['fc'][hex(S.MODE)],) * 4 + (0x30000, 0x60000, 0x20000))
    w = st['fw'] = {}
    for off, vals in ((FR.CNT5, (0, 1, 3, -1)), (FR.CNT7, (0, 0, 1, 2, 5, -1)), (FR.FRAMES, (0, 5, 15, 16, 30)),
                      (FR.MENU_WAIT, (-2, -1, 0, 1, 5)), (0xaf0, (0, 0, 1)), (0xaf4, (0, 1)),
                      (0x9d78, (0, 1, 2)), (0xc40 - 0, (0,))):
        w[hex(off)] = r.choice(vals)
    w[hex(0x14)] = r.getrandbits(32)
    for k in range(3):
        w[hex(0xc7c + 200 * k)] = r.getrandbits(32)
    w['fsize'] = [r.choice((640.0, 480.0, 320.0)), r.choice((384.0, 320.0, 240.0))]
    st['fb'] = {hex(FR.MAP_NAME): r.choice((0, 0, 1)), hex(FR.SUSPEND_SAVED): r.choice((0, 1)),
                hex(FR.TRIG_CLEARED): r.choice((0, 1)), hex(FR.MENU_TOUCH): r.choice((0, 1)),
                hex(0xdc36): r.choice((0, 1)), hex(0xdc31): r.choice((0, 0, 1))}
    st['gc'][hex(FR.GC_MENU_ENABLE)] = r.choice((0, 1, 1, 3))
    st['gc'][hex(VM.GC_BANK)] = r.choice((0, 3, 0xe))
    st['e3'] = int(r.random() < 0.15)
    n_com = len(st['events']) - st['n_map']
    st['k'] = {str(k): r.randrange(max(1, n_com)) for k in (0x1d,)}
    st['k'].update({'47': r.randrange(8), '135': r.choice((0, 1, 2, 5))})      # 0x2f step var, 0x87 steps
    st['buttons'] = [[r.choice((0, 0, 0x101, 0x100, 1)), r.choice((0, 64, 190, 200)), r.getrandbits(32)]
                     for _ in range(2)]
    st['active'] = r.choice((None, None, 'menu', 'save'))
    st['menu_table'] = [r.randrange(20) for _ in range(5)]
    for fr in st['frames']:
        fr.update({'step': r.random() < 0.4, 'map_key': r.random() < 0.2,
                   'player_action': r.random() < 0.2, 'player_state_event': r.random() < 0.1,
                   'menu_done': r.random() < 0.4, 'bgm_playing': r.random() < 0.5,
                   'message_active': r.random() < 0.5, 'connect_busy': r.random() < 0.5})
    return st


SP_ = '_ZN16JobsMenuSlidePad'
TOUCH_NATIVE = (FN + '20ResetSystemMenuStateEv', FN + '30IsScriptButtonSelectPushEnableEv',
                '_ZN13MtxTouchPanel11GetPositionEi', '_ZN7vector2mIERKS_', '_ZN7vector26LengthEv',
                '_ZNK7vector26LengthEv')
TOUCH_HOOKS = {SP_ + '7CalcDirEPf': ('JobsMenuSlidePad::CalcDir', 0), SP_ + '10CalcSubDirEv': ('JobsMenuSlidePad::CalcSubDir', 0),
               SP_ + '10GetPadSizeEv': ('JobsMenuSlidePad::GetPadSize', 0), '_Z6IsIPadv': ('IsIPad', 0),
               '_ZN9GameClass8KeyStateEi': ('GameClass::KeyState', 1),
               '_ZN10MenuWidget15ResetActiveItemEv': ('MenuWidget::ResetActiveItem', 0),
               '_ZN10MenuWidget13SetActiveItemEP8MenuItem': ('MenuWidget::SetActiveItem', 0)}


def gen_ftouch(r):
    """Family ``frame`` with the touch block live (0.38.0): the touch panel (held, a second finger,
    released, tapped, the point), the field widget's active item and result (a button, a script
    button, the pad's tap), the pad (shown, steered, its centre), the pad's direction / length /
    diagonal / size answers, iPad, KeyState, the GameClass key masks and pad type, script-button
    slots; the App key words and the touch bytes are compared after every frame."""
    st = gen_frame(r)
    st['family'] = 'ftouch'
    st['active'] = r.choice((None, None, None, 'pad', 'menu', 'save'))
    ids = [r.randrange(6) for _ in range(8)]
    st['touch'] = {'shown': int(r.random() < 0.6), 'steered': int(r.random() < 0.3),
                   'centre': [f32(r.uniform(60, 600)), f32(r.uniform(60, 330))],
                   'slots': [[r.random() < 0.4, ids[k] if r.random() < 0.85 else -1, r.random() < 0.5] for k in range(8)]
                   if r.random() < 0.6 else [[False, -1, False]] * 8}
    for off, vals in ((0x17544, (0, 0, 0x20000, 0xf0000)), (0x17548, (0, 0, 0x80000)), (0x1a140, (0, 0, 1, 2, 3))):
        st['gc'][hex(off)] = r.choice(vals)
    st['fw'][hex(FR.FRAMES)] = r.choice((14, 15, 16, 16, 30, 30, 30))
    if r.random() < 0.7:                                   # mostly quiet frames: the block's main path
        st['fc'][hex(S.NEXT_MODE)] = st['fc'][hex(S.MODE)]
        st['fw'][hex(FR.CNT7)] = r.choice((0, 0, 0, 1))
    cx, cy = st['touch']['centre']
    for fr in st['frames']:
        near = r.random() < 0.5
        res = r.choice(((0, 0), (0, 0), (0, 0), (1, 1), (1, 2), (1, 3), (1, 0x10000 | r.choice(ids)), (1, 7), (2, 1)))
        fr['touch'] = {'held': r.random() < 0.5, 'held2': r.random() < 0.1, 'up': r.random() < 0.3,
                       'tap': r.random() < 0.5,
                       'pos': [f32(cx + r.uniform(-40, 40)) if near else f32(r.uniform(0, 640)),
                               f32(cy + r.uniform(-40, 40)) if near else f32(r.uniform(0, 384))],
                       'result': list(res), 'dir': r.choice((0, 1, 2, 4, 8, 8, 3, 6, 16)),
                       'length': f32(r.choice((0.0, 0.004, 0.005, 0.03, 0.05, 0.06, 0.4, 1.0))),
                       'sub': r.choice((0, 0, 5, 6, 9, 10, 3, 12)), 'size': f32(r.choice((48.0, 64.0, 64.0, 100.0))),
                       'ipad': r.random() < 0.2, 'key_state': r.random() < 0.2}
    return st


def _frame_const(st):
    const = bytearray(FC_CONST_LEN)
    const[S.TIMER_MAX:S.TIMER_MAX + 4] = _s32b(st['timer_max'])
    const[0xc:0xe] = _s16b(0x100)
    for k, v in st['k'].items():
        const[int(k)] = v
    return bytes(const)


def _frame_snap(r32, r8, snap, buttons):
    out = dict(snap)
    out['fw'] = {hex(off): r32(off) for off in FRAME_WORDS}
    out['fb'] = {hex(off): r8(off) for off in (FR.MAP_NAME, FR.SUSPEND_SAVED, FR.TRIG_CLEARED, FR.MENU_TOUCH)}
    out['buttons'] = buttons
    return out


def arm_frame(o, st):
    _install(o, st)
    F, A = o.F, o.A
    const = _frame_const(st)
    ca = o.alloc(FC_CONST_LEN); o.write(ca, const); o.w64(F + 0xfbc0, ca); o.w64(A + 0x44c90, ca)
    for k, v in st['fw'].items():
        if k == 'fsize':
            o.write(F + 0xc, struct.pack('<ff', *v))
        else:
            o.w32(F + int(k, 16), v)
    for k, v in st['fb'].items():
        o.w8(F + int(k, 16), v)
    o.w8(o.syms['g_IsE3Mode'], st['e3'])
    btn = [o.alloc(0x100) for _ in range(2)]
    for b, (shown, alpha, rgba) in zip(btn, st['buttons']):
        o.write(b + 0xc, struct.pack('<H', shown)); o.w32(b + 0xb0, alpha); o.w32(b + 0x74, rgba)
    o.w64(F + 0xfbe8, btn[0]); o.w64(F + 0xfbf0, btn[1])
    widget = o.alloc(0x100); o.w64(F + 0xfbd8, widget)
    o.w64(widget, {'menu': btn[0], 'save': btn[1]}.get(st['active'], 0))
    o.w64(F + 0xfbe0, o.alloc(0x100))
    touch = o.alloc(0x40)
    o.retval['_Z12GetTouchInfov'] = touch
    for k, v in enumerate(st['menu_table']):
        o.w32(MENU_TABLE + 4 * k, v)
    o.retval['_ZN9GameClass19GetControlMemberPosEv'] = st['control_pos']
    o.native = FRAME_NATIVE
    tch = st.get('touch')
    if tch:                                                # family ftouch: the touch block live
        cell = o.alloc(0x80); o.set_applet(A, cell)        # (App +0x2c / +0x30: the keys it ORs in)
        touch = o.alloc(0x700); o.retval['_Z12GetTouchInfov'] = touch
        o.write(touch + 0x674, struct.pack('<4f', 1.0, 1.0, 0.0, 0.0))
        pad = o.r64(F + 0xfbe0)
        o.w8(pad + 0xa2, tch['shown']); o.w8(pad + 0xa4, tch['steered'])
        o.write(pad + 0xac, struct.pack('<2f', *tch['centre']))
        o.w64(widget, {'menu': btn[0], 'save': btn[1], 'pad': pad, None: 0}[st['active']])
        for k, (present, sid, sel) in enumerate(tch['slots']):
            o.w64(F + 0xfc30 + 8 * k, o.alloc(0x40) if present else 0)
            o.w32(F + 0xfc70 + 4 * k, sid); o.w8(F + 0xfc90 + k, int(sel))
        o.native = FRAME_NATIVE + TOUCH_NATIVE
    frames, hooks, prints, rands = [], [], 0, 0
    try:
        for fr in st['frames']:
            nm = o.r32(F + S.NEXT_MODE)
            if nm >> 16 not in (2, 3, 5, 6):
                frames.append({'stop': nm})
                break
            o.retval['_ZN9GameClass10KeyTriggerEi'] = \
                lambda a, fr=fr: int(fr['map_key'] if a[1] == MAP_KEY else fr['key_select'])
            o.retval['_ZN16PaletteCtrlClass15IsPaletteChangeEi'] = int(fr['palette_busy'])
            o.retval['_ZN14SoundCtrlClass9IsPlayBGMEv'] = int(fr['bgm_playing'])
            o.retval[FN + '17MoveMessageSelectEv'] = int(fr['message_select'])
            o.retval['_ZN9MenuClass8MenuFuncEv'] = int(fr['menu_done'])
            o.retval[FN + '15IsMessageActiveEv'] = int(fr['message_active'])
            o.retval[FN + '11MoveConnectEv'] = int(fr['connect_busy'])

            def move_chara(_a, fr=fr):
                n = o.r32(F + S.TRIG_COUNT)
                if fr['step'] and n < S.TRIG_MAX:
                    o.w32(F + S.TRIG_BASE + 8 * n, FR.STEP_END); o.w32(F + S.TRIG_BASE + 8 * n + 4, 0)
                    o.w32(F + S.TRIG_COUNT, n + 1)
                return 0
            o.retval[FN + '9MoveCharaEv'] = move_chara
            layer, x, y = fr['player']
            o.w32(o.player + 8, layer); o.w32(o.player + 0xc, x); o.w32(o.player + 0x10, y)
            o.w32(o.player + 0x44, 0); o.w32(o.player + 0x68, int(fr['player_action']))
            o.w32(o.player + 0x74, 4 if fr['player_state_event'] else 1)
            if tch:
                ft = fr['touch']
                for off, key in ((6, 'held'), (7, 'held2'), (0x10, 'up'), (0x14, 'tap')):
                    o.w8(touch + off, int(ft[key]))
                o.write(touch + 0x20, struct.pack('<2f', *ft['pos']))
                o.w32(widget + 0x40, ft['result'][0]); o.w32(widget + 0x44, ft['result'][1])

                def calc_dir(a, ft=ft):
                    if a[1]:
                        o.write(a[1], struct.pack('<f', ft['length']))
                    return ft['dir']
                o.retval[SP_ + '7CalcDirEPf'] = calc_dir
                o.retval[SP_ + '10CalcSubDirEv'] = ft['sub']
                o.retval[SP_ + '10GetPadSizeEv'] = FRet((ft['size'],))
                o.retval['_Z6IsIPadv'] = int(ft['ipad'])
                o.retval['_ZN9GameClass8KeyStateEi'] = int(ft['key_state'])
            o.call(FN + '9SceneMainEv', F, max_ins=MAX_INS)
            if o.uc.reg_read(UC_PC) != RET_SENTINEL:
                raise S.Runaway('SceneMain')
            hooks.extend(_hooks(o, dict(FRAME_HOOKS, **TOUCH_HOOKS) if tch else FRAME_HOOKS))
            prints += sum(1 for n, _ in o.calls if '_sprintf' in n)
            rands += sum(1 for n, _ in o.calls if n == '_Z7GetRandv')
            n = o.r32(F + S.TRIG_COUNT)
            trig = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                    for k in range(min(n, 32))]
            buttons = [[struct.unpack('<H', o.read(b + 0xc, 2))[0], o.r32(b + 0xb0), o.r32(b + 0x74)] for b in btn]
            frames.append(_frame_snap(lambda off: o.r32(F + off), lambda off: o.r8(F + off),
                                      _snapshot(o, st, trig), buttons))
            if tch:
                pad = o.r64(F + 0xfbe0)
                frames[-1]['touch'] = {'tap': o.r8(touch + 0x14), 'shown': o.r8(pad + 0xa2),
                                       'steered': o.r8(pad + 0xa4), 'keys': o.r32(cell + 0x2c),
                                       'trigger': o.r32(cell + 0x30)}
    finally:
        o.native = NATIVE
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits), 'rand_used': rands}


def model_frame(st):
    sched, used = build(st)
    m = sched.m
    const = _frame_const(st)
    for k, v in st['fw'].items():
        if k == 'fsize':
            struct.pack_into('<ff', m.fc, 0xc, *v)
        else:
            m.w32(int(k, 16), v)
    for k, v in st['fb'].items():
        m.fc[int(k, 16)] = v
    menu, save = (FR.Button(*b) for b in st['buttons'])
    hooks = []
    sched.hooks = hooks
    frames = []
    tch = st.get('touch')
    t = None
    if tch:
        from ffd.field import hud as HU
        t = HU.FrameTouch(shown=bool(tch['shown']), steered=bool(tch['steered']), centre=tuple(tch['centre']),
                          active=st['active'], slots=[tuple(x) for x in tch['slots']],
                          masks=(st['gc'].get(hex(0x17544), 0), st['gc'].get(hex(0x17548), 0)),
                          pad_type=st['gc'].get(hex(0x1a140), 0))
    for fr in st['frames']:
        nm = m.r32(S.NEXT_MODE)
        if nm >> 16 not in (2, 3, 5, 6):
            frames.append({'stop': nm})
            break
        w = sched.world
        w.player = tuple(fr['player'])
        w.palette_busy = fr['palette_busy']; w.bgm_playing = fr['bgm_playing']
        w.message_select = fr['message_select']
        env = FR.Env(step=fr['step'], map_key=fr['map_key'], key_select=fr['key_select'],
                     player_action=fr['player_action'], player_state_event=fr['player_state_event'],
                     message_select=fr['message_select'], e3=bool(st['e3']), active_item=st['active'],
                     menu_done=fr['menu_done'], message_active=fr['message_active'],
                     bgm_playing=fr['bgm_playing'], connect_busy=fr['connect_busy'],
                     control_pos=st['control_pos'], menu_table=st['menu_table'], touch=t)
        if t is not None:
            ft = fr['touch']
            for key in ('held', 'held2', 'up', 'tap', 'dir', 'length', 'sub', 'size', 'ipad', 'key_state'):
                setattr(t, key, ft[key])
            t.pos, t.result = tuple(ft['pos']), tuple(ft['result'])
        FR.field_frame(sched, const, env, hooks, menu, save)
        _sync_trig_mem(sched)
        trig = [list(x) for x in sched.triggers]
        buttons = [[b.shown, b.alpha, b.rgba & 0xFFFFFFFF] for b in (menu, save)]
        frames.append(_frame_snap(lambda off: m.r32(off), lambda off: m.fc[off], _msnap(sched, trig), buttons))
        if t is not None:
            frames[-1]['touch'] = {'tap': int(t.tap), 'shown': int(t.shown), 'steered': int(t.steered),
                                   'keys': t.keys & 0xFFFFFFFF, 'trigger': t.trigger & 0xFFFFFFFF}
    return {'frames': frames, 'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0,
            'rand_used': used[0]}


# ================================================================== family hits ====
# MoveCharaActiveHit / MoveCharaPassiveHit native on a synthetic chara table (64 records at
# FC+0xc68), CheckMovePass stubbed (its answer an input; x5 / x6 read for dx / dy),
# s_MoveDirToMoves overwritten with a synthetic table; a few calls per case.
from ffd.field import hits as HT  # noqa: E402

HITS_NATIVE = NATIVE + (FN + '18MoveCharaActiveHitEPi', FN + '19MoveCharaPassiveHitEPii')
CMP_SYM = FN + '13CheckMovePassEPiiiiii'


def gen_hits(r):
    st = {'family': 'hits', 'dirs': [r.choice((-1, 0, 1)) for _ in range(16)], 'charas': [],
          'trig': [[r.randrange(0x22), r.randrange(9)] for _ in range(r.choice((0, 0, 3, 31, 32)))]}
    n = r.choice((4, 8, 20, 64))
    spot = [(r.choice((0, 1)), r.randrange(5), r.randrange(5)) for _ in range(4)]
    for k in range(n):
        layer, x, y = r.choice(spot) if r.random() < 0.8 else (r.randrange(3), r.randrange(6), r.randrange(6))
        st['charas'].append({'k': k, 'id': r.choice((k + 1, 0x7d, r.getrandbits(16))), 'layer': layer, 'x': x, 'y': y,
                             'dir': r.randrange(8), 'b49': r.choice((0, 8, 8, 0xff, 0xf7)),
                             'a44': r.randrange(3), 'a68': r.randrange(3), 's78': r.choice((0, 1, 1, 2, 3, 4, 5, 7, 8, 9, -1))})
    st['player'] = r.choice(list(range(n)) + [-1])
    st['calls'] = []
    for _ in range(r.randint(1, 6)):
        kind = r.choice(('active', 'passive'))
        k, d = r.randrange(n), r.randrange(8)
        st['calls'].append([kind, k, d, r.choice((0, 1, 2, 2, 2, 3))])
        if r.random() < 0.75:                              # put someone on the target cell
            mv = st['charas'][k]
            dd = mv['dir'] if kind == 'active' else d
            j = st['player'] if kind == 'passive' and st['player'] >= 0 and r.random() < 0.7 else r.randrange(n)
            b = st['charas'][j]
            if j != k:
                b.update(layer=mv['layer'], x=mv['x'] + st['dirs'][dd], y=mv['y'] + st['dirs'][8 + dd])
                if r.random() < 0.8:
                    b['b49'] |= 8
                if r.random() < 0.5:
                    b['s78'] = 1 if kind == 'passive' else r.choice((0, 3, 5))
                if kind == 'active' and r.random() < 0.6:
                    b['a44'], b['a68'] = 0, r.randint(1, 3)
    return st


def _hits_install_charas(w32, w8, st):
    for c in st['charas']:
        a = S.CHARAS + c['k'] * S.CHARA_SIZE
        w32(a, c['id']); w32(a + 8, c['layer']); w32(a + 0xc, c['x']); w32(a + 0x10, c['y'])
        w32(a + 0x18, c['dir']); w8(a + 0x49, c['b49']); w32(a + 0x44, c['a44']); w32(a + 0x68, c['a68'])
        w32(a + 0x78, c['s78'])


def arm_hits(o, st):
    o.setup()
    F = o.F
    _hits_install_charas(lambda off, v: o.w32(F + off, v), lambda off, v: o.w8(F + off, v), st)
    for k, v in enumerate(st['dirs']):
        o.w32(o.syms[DIRS_SYM] + 4 * k, v)
    o.w64(F + HT.PLAYER_PTR, F + S.CHARAS + st['player'] * S.CHARA_SIZE if st['player'] >= 0 else o.alloc(0x100))
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    hooks, prints = [], 0
    o.native = HITS_NATIVE
    try:
        for kind, k, d, res in st['calls']:
            o.retval[CMP_SYM] = lambda a, res=res: (hooks.append(
                ['FieldClass::CheckMovePass'] + [o.s32(x) for x in a[2:5]] +
                [o.s32(o.uc.reg_read(UC_ARM64_REG_X5)), o.s32(o.uc.reg_read(UC_ARM64_REG_X6))]), res)[1]
            ch = F + S.CHARAS + k * S.CHARA_SIZE
            if kind == 'active':
                o.call(FN + '18MoveCharaActiveHitEPi', F, ch)
            else:
                o.call(FN + '19MoveCharaPassiveHitEPii', F, ch, d)
            prints += sum(1 for n, _ in o.calls if '_sprintf' in n)
    finally:
        o.native = NATIVE
    n = o.r32(F + S.TRIG_COUNT)
    return {'trig': [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                     for k in range(min(n, 32))], 'count': n, 'hooks': hooks, 'prints': prints,
            'null': len(o.null_hits)}


def model_hits(st):
    m = VM.FieldMem()
    _hits_install_charas(m.w32, lambda off, v: m.fc.__setitem__(off, v & 0xff), st)
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'][:S.TRIG_MAX])
    player = S.CHARAS + st['player'] * S.CHARA_SIZE if st['player'] >= 0 else None
    hooks = []
    for kind, k, d, res in st['calls']:
        ch = S.CHARAS + k * S.CHARA_SIZE
        cmp_ = lambda *a, res=res: res  # noqa: E731
        if kind == 'active':
            HT.active_hit(sched, ch, st['dirs'], cmp_, hooks)
        else:
            HT.passive_hit(sched, ch, d, st['dirs'], cmp_, hooks, player)
    return {'trig': [list(x) for x in sched.triggers], 'count': len(sched.triggers),
            'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0}


# ================================================================== family screen ====
# SetFade / MoveFade / MoveShake native (MoveShake then MoveFade each frame, the order of
# MoveMainProcess); GetSin / GetParabolaY stubbed with synthetic functions (presentation
# tables), GameClass::Rand native over a stubbed GetRand sequence; AddTrigger native.
from ffd.field import screen as SC  # noqa: E402

SCREEN_NATIVE = NATIVE + (FN + '7SetFadeEiiii', FN + '8MoveFadeEv', FN + '9MoveShakeEv')
SIN_SYM, PARA_SYM = '_ZN9GameClass6GetSinEi', '_ZN9GameClass12GetParabolaYEiii'


def _syn_sin(v):
    return ((S._s32(v) * 37) % 513) - 256


def _syn_para(a, x, h):
    return S._s32(a * 3 + x * 5 - h * 7)


def gen_screen(r):
    st = {'family': 'screen', 'fade': None, 'shake': {}, 'flash': r.choice((0, 0, 1, 3, 9, -2))}
    if r.random() < 0.7:
        st['fade'] = [r.choice((0, 1, 1, 2)), r.choice((0, 1)), r.getrandbits(32),
                      r.choice((0, 1, 2, 5, 12, 30, -1))]
    else:
        st['fade_words'] = [r.choice((0, 1, 2, 3)), r.choice((0, 1, 2, 3)), r.choice((0, 1)), r.choice((0, 1)),
                            r.getrandbits(8), r.choice((0, 1, 4, 10)), r.choice((0, 3, 10))]
    if r.random() < 0.8:
        sh = st['shake']
        sh['state'] = r.choice((-1, 0, 0, 1, 2, 2, 3))
        sh['wave'] = r.choice((0, 1, 2, 3, 4))
        sh['phase'] = r.choice((0, 5, 0x7ffffffe, r.getrandbits(31)))
        sh['elapsed'] = r.randrange(0, 12)
        sh['duration'] = r.choice((0, 1, 4, 10, 20))
        sh['off'] = [r.randrange(-50, 50), r.randrange(-50, 50)]
        sh['amp'] = [r.choice((0, 3, 16, -5, 100)), r.choice((0, 2, 9, 64))]
        sh['period'] = [r.choice((0, 1, 2, 4, 7, 16, 30, -8)), r.choice((0, 3, 8, 20))]
    st['frames'] = r.randint(1, 30)
    st['rand'] = [r.getrandbits(31) for _ in range(80)]
    st['trig'] = [[1, 0]] * r.choice((0, 0, 0, 30, 32))
    return st


def _screen_words(st, w32):
    if st.get('fade_words'):
        for k, v in zip((SC.FADE_STATE, SC.FADE_NEXT, SC.FADE_DIR, SC.FADE_MODE, SC.FADE_COLOR, SC.FADE_COUNT,
                         SC.FADE_FRAMES), st['fade_words']):
            w32(k, v)
    w32(SC.FLASH, st['flash'])
    sh = st['shake']
    if sh:
        for k, v in ((0, sh['state']), (4, sh['wave']), (0xc, sh['phase']), (0x10, sh['elapsed']),
                     (0x14, sh['duration']), (0x18, sh['off'][0]), (0x1c, sh['off'][1]), (0x20, sh['amp'][0]),
                     (0x24, sh['amp'][1]), (0x28, sh['period'][0]), (0x2c, sh['period'][1])):
            w32(SC.SHAKE + k, v)
    else:
        w32(SC.SHAKE, -1)


def _screen_snap(r32):
    return {'fade': [r32(off) for off in range(SC.FADE_STATE, SC.FLASH + 4, 4)],
            'shake': [r32(SC.SHAKE + k) for k in range(0, 0x40, 4)]}


def arm_screen(o, st):
    o.setup()
    F = o.F
    _screen_words(st, lambda off, v: o.w32(F + off, v))
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    used = o.rand_sequence(st['rand'])
    hooks = []
    o.retval[SIN_SYM] = lambda a: (hooks.append(['GameClass::GetSin', o.s32(a[1])]), _syn_sin(a[1]) & 0xFFFFFFFF)[1]
    o.retval[PARA_SYM] = lambda a: (hooks.append(['GameClass::GetParabolaY'] + [o.s32(x) for x in a[1:4]]),
                                    _syn_para(o.s32(a[1]), o.s32(a[2]), o.s32(a[3])) & 0xFFFFFFFF)[1]
    o.native = SCREEN_NATIVE
    frames, prints = [], 0
    try:
        if st['fade']:
            o.call(FN + '7SetFadeEiiii', F, *[x & 0xFFFFFFFF for x in st['fade']])
        for _ in range(st['frames']):
            n0 = o.r32(F + S.TRIG_COUNT)
            o.call(FN + '9MoveShakeEv', F)
            prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            o.call(FN + '8MoveFadeEv', F)
            prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            n = o.r32(F + S.TRIG_COUNT)
            snap = _screen_snap(lambda off: o.r32(F + off, True))
            snap['new'] = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                           for k in range(n0, n)]
            frames.append(snap)
    finally:
        o.native = NATIVE
    return {'frames': frames, 'hooks': hooks, 'rand_used': len(used), 'prints': prints, 'null': len(o.null_hits)}


def model_screen(st):
    m = VM.FieldMem()
    _screen_words(st, m.w32)
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'])
    seq, used, hooks = list(st['rand']), [0], []

    def rand(n):
        if n == 0:
            return 0
        v = seq[used[0]] & 0x7fffffff if used[0] < len(seq) else 0
        used[0] += 1
        return S._s32(v - SC.sdiv(v, n) * n)

    def sin(v):
        hooks.append(['GameClass::GetSin', v]); return _syn_sin(v)

    def para(a, x, h):
        hooks.append(['GameClass::GetParabolaY', a, x, h]); return _syn_para(a, x, h)
    if st['fade']:
        SC.set_fade(m, *st['fade'])
    frames = []
    for _ in range(st['frames']):
        n0 = len(sched.triggers)
        SC.move_shake(m, sched.add_trigger, rand=rand, sin=sin, parabola=para)
        SC.move_fade(m, sched.add_trigger)
        snap = _screen_snap(lambda off: S._s32(m.r32(off)))
        snap['new'] = [list(x) for x in sched.triggers[n0:]]
        frames.append(snap)
    return {'frames': frames, 'hooks': hooks, 'rand_used': used[0], 'prints': m.prints, 'null': 0}


# ================================================================== family producers ====
# MoveOblique / MoveMapZoom / MoveMessageSelect native frame by frame: the two tweens and the
# message choice (its MenuWidget given real memory, answered per frame); MenuWidget::Update,
# SetMessageNextMode and ResetSystemMenuState stubbed and recorded.
PROD_NATIVE = NATIVE + (FN + '11MoveObliqueEv', FN + '11MoveMapZoomEv', FN + '17MoveMessageSelectEv',
                        FN + '19SetTriggerSelectEndEi')
PROD_HOOKS = {'_ZN10MenuWidget6UpdateEv': ('MenuWidget::Update', 0),
              FN + '18SetMessageNextModeEi': ('FieldClass::SetMessageNextMode', 1),
              FN + '20ResetSystemMenuStateEv': ('FieldClass::ResetSystemMenuState', 0)}


def gen_producers(r):
    st = {'family': 'producers', 'frames': [], 'trig': [[1, 0]] * r.choice((0, 0, 0, 31, 32))}
    for name in ('oblique', 'zoom'):
        n = r.choice((0, 1, 2, 5, 16, 30, -3))
        st[name] = [r.randrange(-500, 500), r.randrange(-300, 300), r.choice((r.randrange(-300, 300), 0x7fff0000)),
                    r.choice((0, 0, 1, n - 1, n, n + 2, -2)), n]
    st['count'] = r.choice((0, 1, 2, 2, 3, 5))
    for _ in range(r.randint(1, 25)):
        st['frames'].append([r.choice((0, 1, 1, 2)), r.choice((0, 1, 1)), r.randrange(-1, 6)])
    return st


def _prod_words(st, w32):
    for name, words in (('oblique', SC.OBLIQUE), ('zoom', SC.MAP_ZOOM)):
        for off, v in zip(words, st[name]):
            w32(off, v)
    w32(SC.CHOICE_COUNT, st['count'])


def _prod_snap(r32, new, ret):
    return {'oblique': [r32(o) for o in SC.OBLIQUE], 'zoom': [r32(o) for o in SC.MAP_ZOOM],
            'choice': r32(SC.CHOICE), 'new': new, 'ret': ret}


def arm_producers(o, st):
    o.setup()
    F = o.F
    _prod_words(st, lambda off, v: o.w32(F + off, v))
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    widget = o.alloc(0x100); o.w64(F + 0xfc00, widget)
    frames, hooks, prints = [], [], 0
    o.native = PROD_NATIVE
    try:
        for state, ok, idx in st['frames']:
            o.w32(widget + 0x40, state); o.w32(widget + 0x44, ok); o.w32(widget + 0x48, idx)
            n0 = o.r32(F + S.TRIG_COUNT)
            for sym in ('11MoveObliqueEv', '11MoveMapZoomEv'):
                o.call(FN + sym, F)
                prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            ret = o.call(FN + '17MoveMessageSelectEv', F) & 1
            prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            hooks.extend(_hooks(o, PROD_HOOKS))
            n = o.r32(F + S.TRIG_COUNT)
            new = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)] for k in range(n0, n)]
            frames.append(_prod_snap(lambda off: o.r32(F + off, True), new, ret))
    finally:
        o.native = NATIVE
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits)}


def model_producers(st):
    m = VM.FieldMem()
    _prod_words(st, m.w32)
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'])
    frames, hooks = [], []
    for state, ok, idx in st['frames']:
        n0 = len(sched.triggers)
        SC.move_tween(m, SC.OBLIQUE, SC.OBLIQUE_END, sched.add_trigger)
        SC.move_tween(m, SC.MAP_ZOOM, SC.MAP_ZOOM_END, sched.add_trigger)
        ret = int(SC.move_message_select(m, {0x40: state, 0x44: ok, 0x48: idx}, sched.add_trigger, hooks))
        frames.append(_prod_snap(lambda off: S._s32(m.r32(off)), [list(x) for x in sched.triggers[n0:]], ret))
    return {'frames': frames, 'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0}


# ================================================================== family message ====
# MoveMessage native frame by frame (with SetMessageNextMode / IsMessageFlags /
# SetMessageFlags / AddTrigger); KeyTrigger answered per frame, the touch info and the applet
# cell given real memory, strlen implemented over emulator memory; field_constant synthetic.
from ffd.field import message as MSG  # noqa: E402

MSG_NATIVE = NATIVE + (FN + '11MoveMessageEv', FN + '18SetMessageNextModeEi', FN + '14IsMessageFlagsEi',
                       FN + '15SetMessageFlagsEib')


def gen_message(r):
    c70 = r.choice((1, 2, 3, 4))
    n = r.choice((1, 1, 2, 3, 5, 8, 9))
    st = {'family': 'message', 'const': {'108': r.choice((0, 1, 3, 6)), '109': r.choice((1, 2, 4)),
                                         '110': r.choice((0, 1, 2, 3, 4, 7)), '112': c70},
          'words': {'mode': r.choice((0, 1, 1, 1, 2, 3, 3, 4, 5, 6)), 'next': None,
                    'style': r.choice((0, 1, 2, 3, 4, 4, 9)), 'flags': r.getrandbits(4),
                    'page': r.choice((0, 0, 1, 2)), 'lines': r.randrange(0, 4), 'chars': r.randrange(0, 4),
                    'timer': r.choice((0, 0, 5, 20)), 'auto': r.choice((0, 0, 0, 1, 3, 8)), 'count': n},
          'text': [bytes(r.randrange(1, 255) for _ in range(r.choice((0, 1, 3, 6, 11)))).hex()
                   for _ in range(max(n, 1) + 2)],
          'trig': [[1, 0]] * r.choice((0, 0, 0, 32))}
    w = st['words']
    w['next'] = w['mode'] if r.random() < 0.6 else r.choice((0, 1, 2, 3, 4, 5))
    st['frames'] = [[int(r.random() < 0.25), r.choice((0, 0, 1)), r.choice((0, 0, 0, 1)), r.choice((0, 0, 1))]
                    for _ in range(r.randint(1, 40))]
    return st


MSG_WORDS = (('mode', MSG.MODE), ('next', MSG.NEXT), ('style', MSG.STYLE), ('flags', MSG.FLAGS),
             ('page', MSG.PAGE), ('lines', MSG.LINES), ('chars', MSG.CHARS), ('timer', MSG.TIMER),
             ('auto', MSG.AUTO), ('count', MSG.COUNT))


def _msg_const(st):
    c = bytearray(FC_CONST_LEN)
    for k, v in st['const'].items():
        c[int(k)] = v
    return bytes(c)


def arm_message(o, st):
    o.setup()
    F = o.F
    cell = o.alloc(0x80); o.set_applet(o.A, cell)
    const = _msg_const(st)
    ca = o.alloc(FC_CONST_LEN); o.write(ca, const); o.w64(F + 0xfbc0, ca); o.w64(o.A + 0x44c90, ca)
    for name, off in MSG_WORDS:
        o.w32(F + off, st['words'][name])
    ptrs = o.alloc(8 * len(st['text']))
    for k, t in enumerate(st['text']):
        b = bytes.fromhex(t) + b'\0'
        a = o.alloc(len(b) + 8); o.write(a, b); o.w64(ptrs + 8 * k, a)
    o.w64(F + 0x370, ptrs)
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    touch = o.alloc(0x40)
    o.retval['_Z12GetTouchInfov'] = touch

    def strlen(a):
        p, n = a[0], 0
        while o.r8(p + n):
            n += 1
        return n
    o.retval['strlen'] = strlen
    frames, prints = [], 0
    o.native = MSG_NATIVE
    try:
        for key, t4, t10, t14 in st['frames']:
            o.retval['_ZN9GameClass10KeyTriggerEi'] = lambda a, key=key: int(key and a[1] == MSG.CONFIRM_KEYS)
            o.w8(touch + 4, t4); o.w8(touch + 0x10, t10); o.w8(touch + 0x14, t14)
            n0 = o.r32(F + S.TRIG_COUNT)
            o.call(FN + '11MoveMessageEv', F)
            prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            n = o.r32(F + S.TRIG_COUNT)
            frames.append({'w': [o.r32(F + off, True) for _, off in MSG_WORDS],
                           'new': [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                                   for k in range(n0, n)],
                           'touch14': o.r8(touch + 0x14), 'keys': o.r32(cell + 0x30)})
    finally:
        o.native = NATIVE
    return {'frames': frames, 'prints': prints, 'null': len(o.null_hits)}


def model_message(st):
    m = VM.FieldMem()
    const = _msg_const(st)
    for name, off in MSG_WORDS:
        m.w32(off, st['words'][name])
    lines = [bytes.fromhex(t) for t in st['text']]
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'])
    applet = {'keys': 0}
    frames = []
    for key, t4, t10, t14 in st['frames']:
        applet['touch14'] = t14
        n0 = len(sched.triggers)
        MSG.move_message(m, const, lines, MSG.Input(bool(key), t4, t10, t14), sched.add_trigger, applet)
        frames.append({'w': [S._s32(m.r32(off)) for _, off in MSG_WORDS],
                       'new': [list(x) for x in sched.triggers[n0:]], 'touch14': applet['touch14'],
                       'keys': applet['keys']})
    return {'frames': frames, 'prints': m.prints, 'null': 0}


# ================================================================== family sentence ====
# MoveSentence native frame by frame; KeyTrigger / the touch press answered per frame; _FREE
# stubbed and recorded (pointers mapped back to slot / string labels).
from ffd.field import sentence as SN  # noqa: E402

SN_NATIVE = NATIVE + (FN + '12MoveSentenceEv',)


def gen_sentence(r):
    st = {'family': 'sentence', 'active': r.choice((0, 1, 1, 1)), 'slots': [], 'frames': [],
          'trig': [[1, 0]] * r.choice((0, 0, 0, 32))}
    for k in range(SN.N_SLOTS):
        if r.random() < 0.25:
            state = r.choice((1, 2, 3, 4))
            st['slots'].append({'k': k, 'index': r.choice((k, k, r.randrange(16))), 'state': state,
                                'next': r.choice((state, state, 0, 1, 2, 3)), 'count': r.randrange(0, 5),
                                'n': r.randrange(0, 4), 'fin': r.choice((0, 1, 3, 6)), 'shown': r.choice((0, 1, 4, 9)),
                                'fout': r.choice((0, 1, 3, 5)), 'flags': r.getrandbits(3),
                                'strings': [r.random() < 0.8 for _ in range(4)], 'table': r.random() < 0.85})
    st['frames'] = [[int(r.random() < 0.2), int(r.random() < 0.1)] for _ in range(r.randint(1, 30))]
    return st


def _sn_words(st, w32, w8):
    w8(SN.ACTIVE, st['active'])
    for k in range(SN.N_SLOTS):
        w32(SN.SLOTS + k * SN.SLOT_SIZE, k)
    for sl in st['slots']:
        b = SN.SLOTS + sl['k'] * SN.SLOT_SIZE
        for off, key in ((0, 'index'), (4, 'state'), (8, 'next'), (0xc, 'count'), (0x10, 'n'), (0x14, 'fin'),
                         (0x18, 'shown'), (0x1c, 'fout'), (0x44, 'flags')):
            w32(b + off, sl[key])


def _sn_snap(r32, r8, table):
    return {'active': r8(SN.ACTIVE), 'w': [r32(off) for off in range(SN.SLOTS, SN.STRINGS, 4)], 'table': table}


def arm_sentence(o, st):
    o.setup()
    F = o.F
    _sn_words(st, lambda off, v: o.w32(F + off, v), lambda off, v: o.w8(F + off, v))
    labels = {}
    for sl in st['slots']:
        if not sl['table'] or o.r64(F + SN.STRINGS + 8 * sl['index']):
            continue
        arr = o.alloc(8 * 4); labels[arr] = [sl['index']]
        for j, present in enumerate(sl['strings']):
            if present:
                a = o.alloc(16); labels[a] = [sl['index'], j]; o.w64(arr + 8 * j, a)
        o.w64(F + SN.STRINGS + 8 * sl['index'], arr)
    for t, p in st['trig']:
        n = o.r32(F + S.TRIG_COUNT)
        o.w32(F + S.TRIG_BASE + 8 * n, t); o.w32(F + S.TRIG_BASE + 8 * n + 4, p); o.w32(F + S.TRIG_COUNT, n + 1)
    touch = o.alloc(0x40)
    o.retval['_Z12GetTouchInfov'] = touch
    frames, hooks, prints = [], [], 0
    o.native = SN_NATIVE
    try:
        for key, press in st['frames']:
            o.retval['_ZN9GameClass10KeyTriggerEi'] = lambda a, key=key: int(key and a[1] == 0x1f03fe)
            o.w8(touch + 0x10, press)
            n0 = o.r32(F + S.TRIG_COUNT)
            o.call(FN + '12MoveSentenceEv', F)
            for nm, a in o.calls:
                if nm == '_Z5_FREEPv':
                    hooks.append(['_FREE'] + labels.get(a[0], ['?']))
            prints += sum(1 for n, _a in o.calls if '_sprintf' in n)
            n = o.r32(F + S.TRIG_COUNT)
            snap = _sn_snap(lambda off: o.r32(F + off, True), lambda off: o.r8(F + off),
                            [int(o.r64(F + SN.STRINGS + 8 * i) != 0) for i in range(16)])
            snap['new'] = [[o.r32(F + S.TRIG_BASE + 8 * k, True), o.r32(F + S.TRIG_BASE + 8 * k + 4, True)]
                           for k in range(n0, n)]
            frames.append(snap)
    finally:
        o.native = NATIVE
    return {'frames': frames, 'hooks': hooks, 'prints': prints, 'null': len(o.null_hits)}


def model_sentence(st):
    m = VM.FieldMem()
    _sn_words(st, m.w32, lambda off, v: m.fc.__setitem__(off, v & 0xff))
    strings = {}
    for sl in st['slots']:
        if sl['table'] and strings.get(sl['index']) is None:
            strings[sl['index']] = [True if p else None for p in sl['strings']]
    sched = S.Scheduler(m, [], 0, None)
    sched.triggers.extend((t, p) for t, p in st['trig'])
    frames, hooks = [], []
    for key, press in st['frames']:
        n0 = len(sched.triggers)
        SN.move_sentence(m, strings, bool(key or press), sched.add_trigger, hooks)
        snap = _sn_snap(lambda off: S._s32(m.r32(off)), lambda off: m.fc[off],
                        [int(strings.get(i) is not None) for i in range(16)])
        snap['new'] = [list(x) for x in sched.triggers[n0:]]
        frames.append(snap)
    return {'frames': frames, 'hooks': [list(h) for h in hooks], 'prints': m.prints, 'null': 0}


if __name__ == '__main__':
    sys.exit(main())
