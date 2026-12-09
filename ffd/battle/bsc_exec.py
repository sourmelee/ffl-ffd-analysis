"""``BattleClass::BattleScriptExec`` (fx:68793) with the whole op set, inside the action
layer — the battle-script frame loop as it runs *in battle* (monster AI turns, counter /
death / init hooks, formation monitors, bank-1 ability and spell scripts), including the
BattleClass side of every op: value / flag / status banks (``BSC_GetValue`` / ``SetValue`` /
``GetFlag`` / ``SetFlag`` / ``GetParamValue`` / ``SetParamValue`` / ``GetStatus`` /
``SetStatus`` / ``SearchCharacter`` / ``GetOtherValue`` / ``SetOtherValue``), targeting
(``BSC_SetTarget``), the ``ATTACK`` op (``script_attack``), messages and presentation waits.

Transcribed from the decompile (fx:68793–70590, c:91118–93075) and verified against the
machine code by ``tools/action_oracle.py`` kind ``ai`` (random scripts over these ops, run
by the original ``BattleScadule`` frame after frame).  The pure frame semantics are shared
with ``ffd.bsc.vm`` (ARM-differential-tested separately).

Presentation calls (sound, palettes, effects, models, message parsing, sprite moves) are
recorded as hooks in the original's call order and report "idle" / 0, like the oracle's
stubs.  Not modelled (raise ``NotImplementedError``): stopping a running BG effect (0x36
mode ≠ 0 with a live ``MtxEfcCtrl``).  ``F3`` needs the battle UI (``Battle.ui_auto``; None = no UI, the
original then goes through NULL)."""
from __future__ import annotations

from typing import Optional

from .actor import Battle, Btlact, OriginalNullDeref, call, deref, TSAVE_COUNT, TSAVE_WORDS
from .cint import cdiv, s32
from . import auto as AU
from . import death as DE
from . import magic as MG
from . import scheduler as SC
from . import script_attack as SA
from . import status as ST

MASK = 0xFFFFFFFF
#: ops this executor refuses (NotImplementedError) — everything else is modelled; an op the
#: original's switch does not list ends the frame, as in the original
UNMODELLED_OPS = frozenset()


def _w(code, p):                      # GetBuffToWord: BE s16
    v = (code[p] << 8) | code[p + 1]
    return v - 0x10000 if v & 0x8000 else v


def _l(code, p):                      # GetBuffToLong: BE s32
    return s32(int.from_bytes(bytes(code[p:p + 4]), 'big'))


_COLOR_CACHE: dict = {}


def load_color_table(so_path: Optional[str] = None):
    """``GameClass::_color_tbl`` (27 × u32 at ELF file offset 0x319a50) from the user's
    ``libjniproxy.so`` (``$FFD_LIBJNIPROXY`` or the project's extracted APK); None if absent."""
    import os
    import struct
    p = so_path or os.environ.get('FFD_LIBJNIPROXY')
    if not p:
        here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        p = os.path.join(os.path.dirname(here), 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
    if p in _COLOR_CACHE:
        return list(_COLOR_CACHE[p]) if _COLOR_CACHE[p] is not None else None
    tbl = None
    if os.path.isfile(p):
        with open(p, 'rb') as fh:
            fh.seek(0x319a50)
            tbl = struct.unpack('<27I', fh.read(108))
    _COLOR_CACHE[p] = tbl
    return list(tbl) if tbl is not None else None


def _frame(bt: Battle):
    return bt.frames[bt.script_top]


def _sel(bt: Battle, sel: Optional[int] = None) -> Optional[Btlact]:
    s = _frame(bt)['sel'] if sel is None else sel
    return bt.actors.get(s) if 0 <= s <= 12 else None


def _tsave_tail(bt: Battle) -> bytearray:
    return bytearray([bt.hooks_off & 0xff] + [v & 0xff for v in bt.hook0_done] + list(bt.tsave_pad))


def tsave_get(bt: Battle, i: int) -> int:
    """Word i of the TARGET_SAVE memory (BC+0x89cc + 4i); words from TSAVE_WORDS on are the
    bytes of ``hooks_off`` / ``hook0_done`` / ``tsave_pad``."""
    if i < TSAVE_WORDS:
        return s32(bt.tsave[i])
    t = _tsave_tail(bt)
    j = 4 * (i - TSAVE_WORDS)
    return s32(int.from_bytes(t[j:j + 4], 'little'))


def tsave_set(bt: Battle, i: int, v: int) -> None:
    if i < TSAVE_WORDS:
        bt.tsave[i] = s32(v)
        return
    t = _tsave_tail(bt)
    j = 4 * (i - TSAVE_WORDS)
    t[j:j + 4] = (v & 0xFFFFFFFF).to_bytes(4, 'little')
    bt.hooks_off = t[0]
    bt.hook0_done = list(t[1:14])
    bt.tsave_pad = bytearray(t[14:20])


def var(bt: Battle, k: int) -> int:
    """Battle variable k (``BC+0x87cc + 4k``)."""
    if 0 <= k < 128:
        return s32(bt.bsc_vars.get(k, 0))
    if 128 <= k < 128 + TSAVE_WORDS + 5:                # unchecked index: the TARGET_SAVE memory
        return tsave_get(bt, k - 128)
    raise NotImplementedError(f'battle var {k} outside BC+0x87cc..+0x8ba0')


# ------------------------------------------------------------------ flags ---

def get_flag(bt: Battle, bank: int, key: int) -> bool:
    """``BSC_GetFlag`` c:91118."""
    a = _sel(bt)
    if bank == 0:
        return bool(a.b[0x260 + key]) if a is not None else False
    if bank == 1:
        if a is None:
            return False
        if not key >> 15 & 1:
            w = {0x3000: 0xc0, 0x2000: 0xbc, 0x1000: 0xb8}.get(key & 0xf000)
            return bool(a.u32(w) >> (key & 31) & 1) if w is not None else False
        off = {0: 0x62f, 1: 0x630, 2: 0x631, 3: 0x15c}.get(key & 0xfff)
        return bool(a.b[off]) if off is not None else False
    if bank == 2:
        return bool(bt.bsc_flags.get(key, 0))
    if bank in (3, 4):
        bt.hook('FieldClass::IsFlagEnabled')
        return False
    if bank == 5:
        if (key & 0xf000) != 0x8000:
            w = {0x1000: bt.control_flags, 0: bt.start_flags}.get(key & 0xf000)
            return bool((w & MASK) >> (key & 31) & 1) if w is not None else False
        return bool({0: bt.battle_menu_on, 1: bt.bsc_x6e7b, 2: bt.script_hold,
                     3: bt.dmg_wait_force}.get(key & 0xfff, 0))
    return False


def set_flag(bt: Battle, bank: int, key: int, v: bool) -> None:
    """``BSC_SetFlag`` c:91229."""
    a = _sel(bt)
    v = 1 if v else 0
    if bank == 0:
        if a is not None:
            a.b[0x260 + key] = v
    elif bank == 1:
        if a is None:
            return
        if not key >> 15 & 1:
            w = {0x3000: 0xc0, 0x2000: 0xbc, 0x1000: 0xb8}.get(key & 0xf000)
            if w is not None:
                m = 1 << (key & 31)
                a.set32(w, (a.u32(w) | m) if v else (a.u32(w) & ~m))
        else:
            off = {0: 0x62f, 1: 0x630, 2: 0x631}.get(key & 0xfff)
            if off is not None:
                a.b[off] = v
    elif bank == 2:
        bt.bsc_flags[key] = v
    elif bank in (3, 4):
        bt.hook('FieldClass::SetFlag')
    elif bank == 5:
        if not key >> 15 & 1:
            m = 1 << (key & 31)
            if (key & 0xf000) == 0x1000:
                bt.control_flags = (bt.control_flags | m) if v else (bt.control_flags & ~m)
            elif (key & 0xf000) == 0:
                bt.start_flags = (bt.start_flags | m) if v else (bt.start_flags & ~m)
        else:
            k = key & 0xfff
            if k == 0:
                bt.battle_menu_on = v
            elif k == 1:
                bt.bsc_x6e7b = v
            elif k == 2:
                bt.script_hold = v
            elif k == 3:
                bt.dmg_wait_force = v


# ----------------------------------------------------------------- values ---

def get_param_value(bt: Battle, a: Btlact, key: int) -> int:
    """``BSC_GetParamValue`` c:92849 (keys through the jump table at ELF 0x3186cc)."""
    enemy = a.i32(0x14) != 0
    mon = bt.monsters.get(a.i32(0x10)) if enemy else None
    m = a.member if not enemy else None
    if 0 <= key <= 0x70:
        if key in _PLAIN:
            return a.i32(_PLAIN[key])
        if key == 7:
            return s32(a.i32(0x2c) - a.i32(0x30))
        if key == 8:
            return s32(a.i32(0x34) - a.i32(0x38))
        if key in (9, 10):
            mx, cur = (a.i32(0x2c), a.i32(0x30)) if key == 9 else (a.i32(0x34), a.i32(0x38))
            return 0 if mx == 0 else s32(cdiv(s32(cur * 100), mx))
        if key == 52:
            if not enemy:
                return m.b[0x31] if m is not None else 0
            return mon.b[9] if mon is not None else 0
        if key == 56:
            if not enemy:
                if m is None:
                    return 0
                c = m.b[0x30]
                return c - 0x100 if c & 0x80 else c
            return a.i32(0x10)
        if key == 110:
            return mon.get(0x44, 'i16') if mon is not None else 0
        if key == 111:
            return mon.b[0x3f] if mon is not None else 0
        if key == 112:
            return mon.i32(0x14) if mon is not None else 0
    if 0 <= key - 200 < 0x2c:
        return a.i32(0x1b0 + 4 * (key - 200))
    if 0 <= key - 250 < 0x20:
        return m.i32(0x138 + 4 * (key - 250)) if m is not None else 0
    return 0


_PLAIN = {0: 0x19c, 1: 0x1a0, 2: 0x28, 3: 0x2c, 4: 0x34, 5: 0x30, 6: 0x38, 11: 0x4c, 12: 0x54,
          13: 0x58, 14: 0x5c, 15: 0x60, 16: 0x64, 17: 0x3c, 18: 0x40, 19: 0x48, 20: 0x44, 21: 0x68,
          22: 0x148, 23: 0x150, 24: 0x138, 25: 0x140, 26: 0x144, 27: 0x14c, 50: 0xa0, 51: 0x14,
          53: 0x174, 54: 0xa4, 55: 0x4, 100: 0xc8, 101: 0xd0, 102: 0xcc, 103: 0xd4}

#: BSC_SetParamValue key -> BTLACT offset (plain stores)
_SET_PLAIN = {0: 0x19c, 1: 0x1a0, 2: 0x28, 3: 0x2c, 4: 0x34, 6: 0x38, 11: 0x4c, 12: 0x54,
              13: 0x58, 14: 0x5c, 15: 0x60, 16: 0x64, 17: 0x3c, 18: 0x40, 19: 0x48, 20: 0x44,
              21: 0x68, 22: 0x148, 23: 0x150, 24: 0x138, 25: 0x140, 26: 0x144, 27: 0x14c,
              53: 0x174, 54: 0xa4, 100: 0xc8, 101: 0xd0, 102: 0xcc, 103: 0xd4}


def set_param_value(bt: Battle, key: int, v: int) -> None:
    """``BSC_SetParamValue`` c:92434: negative values become 0 for keys < 100."""
    a = _sel(bt)
    if a is None:
        return
    if v < 0 and key <= 99:
        v = 0
    if key in _SET_PLAIN:
        a.set32(_SET_PLAIN[key], v)
    elif key == 5:
        a.set32(0x30, v)
        mx = a.i32(0x2c)
        old = a.u32(0xb8)
        # maxHP / 8 with C rounding toward zero (iVar7 >> 3 after the +7 bias)
        new = (old & 0xc0000000) | (old & 0x1fffffff) | (int(s32(v) <= cdiv(mx, 8)) << 29)
        a.set32(0xb8, new)
        if new != old:
            bt.hook('SetChrWaitAnim')
    elif key == 7:
        a.set32(0x30, max(0, s32(a.i32(0x2c) - v)))
    elif key == 8:
        a.set32(0x38, max(0, s32(a.i32(0x34) - v)))
    elif key == 9:
        a.set32(0x30, max(0, cdiv(s32(a.i32(0x2c) * v), 100)))
    elif key == 10:
        a.set32(0x38, max(0, cdiv(s32(a.i32(0x34) * v), 100)))
    elif key == 50:
        a.set32(0xa0, v & 1)
        bt.hook('SetPlayerBasePos')
    elif 0 <= key - 200 < 0x2c:
        a.set32(0x1b0 + 4 * (key - 200), v)


def get_other_value(bt: Battle, key: int) -> int:
    """``BSC_GetOtherValue`` c:92737."""
    if not 0 <= key <= 0x69:
        return 0
    if key == 0:
        bt.hook('GameClass::GetMoney')
        return 0
    simple = {1: bt.exp_total, 2: bt.gil_total, 3: bt.ap_total, 4: bt.stolen_item, 5: bt.stolen_gil,
              0x32: bt.time_unit, 0x33: bt.tick_count, 100: bt.bsc_other100,
              0x65: len(bt.cur_targets), 0x68: bt.party_joins, 0x69: bt.enemy_count}
    if key in simple:
        return s32(simple[key])
    if key == 0x34:
        return 0 if bt.time_unit == 0 else cdiv(s32(bt.tick_count), s32(bt.time_unit))
    if key in (0x66, 0x67):
        slots = range(0, bt.party_count + 1) if key == 0x66 else range(5, 13)
        if key == 0x66 and bt.party_count < 0:
            return 0
        n = tot = 0
        for s in slots:
            x = bt.actors.get(s)
            if x is not None and x.present and not x.b[0xb4] & 0xc0:
                n += 1
                tot = s32(tot + x.i32(0x28))
        return cdiv(tot, n) if n else 0
    return 0


def set_other_value(bt: Battle, key: int, v: int) -> None:
    """``BSC_SetValue`` bank 6 (c:91430)."""
    if key == 0:
        bt.hook('GameClass::SetMoney')
    elif key == 1:
        bt.exp_total = v
    elif key == 2:
        bt.gil_total = v
    elif key == 3:
        bt.ap_total = v
    elif key == 4:
        bt.stolen_item = v
    elif key == 5:
        bt.stolen_gil = v
    elif key == 0x33:
        bt.tick_count = v
    elif key == 100:
        bt.bsc_other100 = v


def get_value(bt: Battle, bank: int, key: int, sel: Optional[int] = None) -> int:
    """``BSC_GetValue`` c:91350 (``sel`` overrides the frame's selected actor — the
    ATTACK formula's per-target read)."""
    key = s32(key)
    if bank == 0:
        return key
    if bank == 3:
        return var(bt, key)
    if bank == 5:
        u = key & MASK
        lo, span = u >> 16, (u & 0xffff) - (u >> 16)
        return lo if span < 0 else s32(bt.rand(span + 1) + lo)
    if bank == 6:
        return get_other_value(bt, key)
    if bank == 4:
        u = key & MASK
        iid = u >> 16
        if iid == 0x1000:
            a = _sel(bt, sel)
            iid = deref(a, 'BSC_GetValue item bank: selected actor').i32(0x470)
        if not 0 <= iid < 0x280:
            bt.hook('GameClass::_sprintf')           # GetItemData's range error
            return 0
        it = bt.items.get(iid)
        if (u & 0xffff) == 1:
            return (it or A_ITEM()).get(0x38, 'i16')
        if (u & 0xffff) == 0:
            return s32(bt.bag.get(iid, 0))
        return 0
    a = _sel(bt, sel)
    if a is None:
        return 0
    if bank == 2:
        return get_param_value(bt, a, key)
    if bank == 1:
        return a.i32(0x270 + 4 * key)
    return 0


def A_ITEM():
    from .actor import Item
    return Item()


def set_value(bt: Battle, bank: int, key: int, v: int) -> None:
    """``BSC_SetValue`` c:91430."""
    key, v = s32(key), s32(v)
    a = _sel(bt)
    if bank == 1:
        if a is not None:
            a.set32(0x270 + 4 * key, v)
    elif bank == 2:
        set_param_value(bt, key, v)
    elif bank == 3:
        if 0 <= key < 128:
            bt.bsc_vars[key] = v
        elif 128 <= key < 128 + TSAVE_WORDS + 5:           # unchecked index: TARGET_SAVE memory
            tsave_set(bt, key - 128, v)
        else:
            raise NotImplementedError(f'battle var {key} outside BC+0x87cc..+0x8ba0')
    elif bank == 4:
        u = key & MASK
        iid = u >> 16
        if iid == 0x1000:
            iid = deref(a, 'BSC_SetValue item bank: selected actor').i32(0x470)
        if (u & 0xffff) == 0:
            bt.bag[iid] = v
            bt.hook('GameClass::AddItem', iid, 0)
    elif bank == 6:
        set_other_value(bt, key, v)


# ----------------------------------------------------------------- status ---

_STATUS = {0: 0xb4, 1: 0xb8, 2: 0x70, 3: 0x74, 4: 0x78, 5: 0x7c, 6: 0x84, 7: 0x1a4, 8: 0x1a8, 9: 0x94}


def get_status(bt: Battle, field: int) -> int:
    """``BSC_GetStatus`` c:91550."""
    a = _sel(bt)
    if a is None or field not in _STATUS:
        return 0
    return a.u32(_STATUS[field])


def set_status(bt: Battle, field: int, v: int) -> None:
    """``BSC_SetStatus`` (jump table at ELF 0x31859c): a plain store."""
    a = _sel(bt)
    if a is None or field not in _STATUS:
        return
    a.set32(_STATUS[field], v)


def search_character(bt: Battle, kind: int, ident: int) -> Optional[Btlact]:
    """``BSC_SearchCharacter`` c:91610."""
    ac = bt.actors
    if kind == 0:
        return ac.get(_frame(bt)['owner'])
    if kind == 1:
        for s in range(max(0, bt.party_count)):
            x = ac.get(s)
            if x is not None and x.present and x.i32(0x10) == ident:
                return x
        return None
    if kind == 2:
        for s in range(5, 13):
            x = ac.get(s)
            if x is not None and x.present and x.i32(0x10) == ident:
                return x
        return None
    if kind == 3:
        if 0 <= ident < len(bt.cur_targets):
            return bt.cur_targets[ident]
    return None


def _selector(bt: Battle, sel: int):
    """``BSC_SetEventStartParam`` / SHOW / HIDE selector: 0 the selected actor, 1 the
    party, 2 slots 5..12, 3 the resolved targets, other all 13 slots."""
    ac = bt.actors
    if sel == 0:
        return None                  # caller handles (NULL checks differ)
    if sel == 1:
        return [ac.get(s) for s in range(0, max(0, bt.party_count))]
    if sel == 2:
        return [ac.get(s) for s in range(5, 13)]
    if sel == 3:
        return list(bt.cur_targets)
    return [ac.get(s) for s in range(13)]


def set_event_start_param(bt: Battle, x: Optional[Btlact], on: bool, revive: bool) -> None:
    """``BSC_SetEventStartParam(BTLACT&, bool, bool)`` c:93115."""
    x = deref(x, 'BSC_SetEventStartParam: actor')
    if not x.present:
        return
    if not on:
        x.set32(0xc0, x.act & 0xfeffffff)
        bt.hook('SetChrWaitAnim')
        return
    x.or32(0xc0, 0x1000000)
    if not revive or x.i32(0x14) != 0:
        bt.hook('SetChrWaitAnim')
        return
    st = x.u32(0xb4)
    if not st >> 7 & 1:
        if not st >> 6 & 1:
            bt.hook('SetChrWaitAnim')
            return
        x.set32(0xb4, st & 0xffffffbf)
    else:
        x.set32(0x30, 1)
        x.set32(0xb4, st & 0xffffff7f)
        s = x.u32(0xb8)
        x.set32(0xb8, (s & 0xc0000000) | (s & 0x1fffffff) | (int(7 < x.i32(0x2c)) << 29))
        bt.hook('SetBtlPlayerModel')
        st = x.u32(0xb4)
        if st >> 6 & 1:
            x.set32(0xb4, st & 0xffffffbf)
    bt.hook('SetStatusPal')
    bt.hook('SetChrWaitAnim')


def _msg_timer40(bt: Battle) -> int:
    return max(1, cdiv(s32(bt.msg_unit * 40), 16))


def _pick_random_action(bt: Battle, code, pc: int, n: int):
    total = sum(code[pc + 2 + 4 * k] for k in range(n))
    r = bt.rand(total)
    for k in range(n):
        r -= code[pc + 2 + 4 * k]
        if r < 1:
            return code[pc + 3 + 4 * k], _w(code, pc + 4 + 4 * k)
    return -1, -1


# ------------------------------------------------------------- frame loop ---

def battle_script_exec(bt: Battle) -> int:
    """One ``BattleScriptExec`` call: runs the top frame (only while its sequence number
    is not below BC+0x8130) until an op yields, a frame is popped, or pc becomes 0.
    Returns 1 when the script waits (an ACTION was queued or a presentation wait set)."""
    from . import action as AC
    top = bt.script_top
    if top < 0 or bt.seq > bt.frame_seq[top]:
        return 0
    fr = bt.frames[top]
    pc = fr['pc']
    if pc == 0:
        fr['pc'] = 0
        return 0
    code = bt.bsc_image
    ret = 0

    def pop():
        # switchD_0048c604_caseD_12: the frame is popped, nothing is returned
        DE.pop_frame(bt)
        return 0

    while True:
        fr = bt.frames[bt.script_top]
        op = code[pc]
        fr['op'] = op
        if op == 0:
            return pop()
        cont = True
        nxt = pc + 1
        a = _sel(bt)
        if op == 0x01:                                          # JMP
            nxt = pc + 1 + _w(code, pc + 1)
        elif op == 0x02:                                        # WAIT
            bt.wait_time = max(bt.wait_time, code[pc + 1])
            bt.wait_flags |= 2
            fr['pc'] = pc + 2
            return 1
        elif op in (0x03, 0x04):                                # BGM
            bt.hook('SoundCtrlClass::ReserveBGM', code[pc + 1] if op == 0x03 else 0, 0)
            nxt = pc + 2 if op == 0x03 else pc + 1
        elif op in (0x05, 0x06):                                # SE
            bt.hook('SoundCtrlClass::ReserveSE2')
            nxt = pc + 2 if op == 0x05 else pc + 1
        elif op == 0x07:                                        # FLAG
            bank, key, mode = code[pc + 1], _w(code, pc + 2), code[pc + 4]
            v = get_flag(bt, bank, key)
            v = (not v) if mode == 2 else (False if mode == 1 else (True if mode == 0 else v))
            set_flag(bt, bank, key, v)
            nxt = pc + 5
        elif op == 0x08:                                        # CALC
            db, dk, c, sb, sk = code[pc + 1], _l(code, pc + 2), code[pc + 6], code[pc + 7], _l(code, pc + 8)
            d = get_value(bt, db, dk)
            s = get_value(bt, sb, sk)
            if c == 1:
                r = s32(s + d)
            elif c == 2:
                r = s32(d - s)
            elif c == 3:
                r = s32(s * d)
            elif c == 4:
                r = cdiv(d, s) if s != 0 else s
            elif c == 5:
                r = s32(d - s32(cdiv(d, s) * s)) if s != 0 else s
            elif c == 6:
                r = min(d, s)
            elif c == 7:
                r = max(d, s)
            elif c == 8:
                r = s32(abs(s))
            elif c == 0:
                r = s
            else:                                               # op > 8: the jump table's
                r = d                                           # default keeps the destination
            set_value(bt, db, dk, r)
            nxt = pc + 12
        elif op == 0x09:                                        # IF
            nxt = _if(bt, code, pc)
        elif op == 0x0a:                                        # TARGET
            call(bt, 'BSC_SetTarget', AC.bsc_set_target, bt, code[pc + 1])
            nxt = pc + 2
        elif op == 0x0b:                                        # SELECT
            kind, ind, ident = code[pc + 1], code[pc + 2], _w(code, pc + 3)
            if ind:
                ident = var(bt, ident)
            x = call(bt, 'BSC_SearchCharacter', lambda: search_character(bt, kind, ident) or 0)
            fr['sel'] = x.party_slot if x else -1
            nxt = pc + 5
        elif op == 0x0c:                                        # MSG
            mode = code[pc + 3]
            bt.hook('GameClass::StrParseMessageOneLine')
            bt.msg_on = 1
            bt.hook('__strcpy_chk')
            bt.msg_timer = -1 if mode else 0x28
            bt.msg_icon = -1
            if mode == 0:
                bt.msg_timer = _msg_timer40(bt)
            nxt = pc + 4
        elif op == 0x0d:                                        # MSG_CLOSE
            bt.msg_on = 0
        elif op == 0x0e:                                        # MSG_WAIT
            bt.wait_flags |= 0x100
            if bt.msg_timer == -1:
                bt.msg_timer = _msg_timer40(bt)
            fr['pc'] = pc + 1
            return 1
        elif op == 0x0f:                                        # BOTTOM_MSG
            bt.hook('GameClass::StrParseMessageOneLine')
            bt.hook('StartBottomMessage')
            nxt = pc + 3
        elif op == 0x10:                                        # BOTTOM_MSG_END
            bt.bottom_msg, bt.bottom_msg2 = 0, 1
        elif op == 0x11:                                        # BOTTOM_MSG_WAIT
            bt.wait_flags |= 0x200
            fr['pc'] = pc + 1
            return 1
        elif op == 0x15:                                        # ANIM
            nxt = pc + 3
            if a is not None:
                bt.hook('SetChrWaitAnim' if code[pc + 1] == 0xff else 'MtxAnmCtrl::SetAnimeID')
        elif op == 0x16:                                        # PAL_FX
            nxt = pc + 4
            kind, rot = code[pc + 1], code[pc + 2]
            if rot in (0, 1):
                if kind == 1:
                    bt.hook('SetTargetPalRotate' if rot == 1 else 'SetTargetPalFade')
                elif kind == 0 and a is not None:
                    bt.hook('SetPalRotate' if rot == 1 else 'SetPaletteFade')
        elif op == 0x17:                                        # PAL_RESET
            bt.hook('BSC_SetPaletteNormal')
            nxt = pc + 2
        elif op == 0x18:                                        # FADE
            _fade(bt, code, pc)
            nxt = pc + 7
        elif op == 0x19:                                        # FADE_CLEAR
            w = code[pc + 1]
            if w == 2:
                bt.hook('SetBtlBgFadeEvent')
            elif w == 1:
                bt.screen_fx2 &= 0xffffffc0
            elif w == 0:
                bt.screen_fx1 &= 0xffffffc0
            nxt = pc + 2
        elif op == 0x1a:                                        # FADE_WAIT
            w = code[pc + 1]
            bt.wait_flags |= {2: 0x400, 1: 0x20, 0: 0x10}.get(w, 0)
            fr['pc'] = pc + 2
            return 1
        elif op == 0x1b:                                        # EFFECT
            _effect(bt, code, pc, fr)
            nxt = pc + 8
        elif op == 0x1c:                                        # EFFECT_WAIT
            bt.wait_flags |= 8
            fr['pc'] = pc + 1
            return 1
        elif op == 0x1d:                                        # ACTOR_EVENT
            nxt = pc + 5
            if a is not None:
                a.set32(0x190, code[pc + 1] + 1)
                a.set32(0x194, _w(code, pc + 2))
                a.set32(0x198, code[pc + 4])
        elif op == 0x1e:                                        # SET_ROLE
            which, kind, ind, ident = code[pc + 1], code[pc + 2], code[pc + 3], _w(code, pc + 4)
            if ind:
                ident = var(bt, ident)
            x = call(bt, 'BSC_SearchCharacter', lambda: search_character(bt, kind, ident) or 0)
            if x:
                fr['a2' if which else 'a1'] = x.party_slot
            nxt = pc + 6
        elif op == 0x32:                                        # SHAKE
            bt.shake_ec = 0
            bt.shake_f0, bt.shake_f4 = code[pc + 1], code[pc + 2]
            bt.shake_f8 = 0
            bt.shake_fc = code[pc + 3]
            bt.shake_e4, bt.shake_e8 = 1, 0
            nxt = pc + 4
        elif op == 0x33:                                        # SHAKE_STOP
            bt.shake_e4 = bt.shake_e8 = bt.shake_ec = bt.shake_f0 = 0
            bt.shake_fc = bt.shake_f4 = bt.shake_f8 = 0
        elif op == 0x34:                                        # LOAD_BG: btlbg{a}_{b}.dat and the
            bt.hook('__vsprintf_chk')                           # battlefield element is reset
            bt.hook('PaletteCtrlClass::ReadResourceImageForICP')
            bt.field_element = bt.field_element_pct = bt.field_element_turns = 0
            nxt = pc + 3
        elif op == 0x36:                                        # BG_EFFECT
            if code[pc + 1] == 0:
                bt.hook('SetBtlBgEffect')                       # slot, kind table, s16, u8
            elif bt.bg_effects.get(code[pc + 2]):
                raise NotImplementedError('BG_EFFECT stop of a running MtxEfcCtrl')
            nxt = pc + 7
        elif op == 0x3d:                                        # JOIN_PARTY
            _join_party(bt, code[pc + 1])
            nxt = pc + 2
        elif op == 0xf3:                                        # Auto-battle off: the battle UI's
            if bt.ui_auto is None:                              # toggle *(*(*(BC+0x6e40)+0xb0)+8)+0x12
                raise OriginalNullDeref('BSC F3: no battle UI (BC+0x6e40)')
            bt.ui_auto = 0
        elif op == 0x35:                                        # ENEMY_MODEL
            r = _enemy_model(bt, code, pc, a)
            if r is not None:
                fr['pc'] = r
                return 1
            nxt = pc + 5
        elif op == 0x37:                                        # STATUS_BITS
            field, mask, mode = code[pc + 1], _l(code, pc + 2) & MASK, code[pc + 6]
            v = a.u32(_STATUS[field]) if (a is not None and field in _STATUS) else 0
            if mode == 1:
                v &= ~mask & MASK
            elif mode == 0:
                v |= mask
            nxt = pc + 7
            if a is not None and field in _STATUS:
                a.set32(_STATUS[field], v)
        elif op == 0x38:                                        # PLAYER_MODEL
            nxt = pc + 5
            if a is not None and a.i32(0x14) == 0:
                member = deref(a.member, 'BSC PLAYER_MODEL: player without MEMBER_STATUS')
                mdl = _w(code, pc + 1)
                member.put(0xb2, mdl, 'i16')
                member.b[0xb0] = int(mdl != 0)
                member.b[0xb4] = code[pc + 3]
                member.b[0xb5] = code[pc + 4]
                bt.hook('SetBtlPlayerModel')
                bt.hook('SetChrWaitAnim')
        elif op == 0x3c:                                        # PLAY_ACTION_1D
            if a is not None:
                call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x1d)
            fr['pc'] = pc + 1
            return 1
        elif op == 0x47:                                        # TARGET_SAVE
            k = code[pc + 1]
            nxt = pc + 2
            if k < 9:                                           # BSC_TargetSave c:91845
                tsave_set(bt, TSAVE_COUNT + k, len(bt.cur_targets))
                for i, x in enumerate(bt.cur_targets):
                    tsave_set(bt, 13 * k + i, x.party_slot if x is not None else -1)
        elif op == 0x48:                                        # TARGET_LOAD
            k = code[pc + 1]
            nxt = pc + 2
            if k < 9:                                           # BSC_TargetLoad
                n = tsave_get(bt, TSAVE_COUNT + k)
                if n > 13:                                      # slot 8's count word is hooks_off +
                    raise NotImplementedError(                  # hook0_done[0..2]: the copy overruns
                        f'TARGET_LOAD {k}: count {n} overruns the target list (memory corruption)')
                old, stale = bt.cur_targets, bt.cur_stale
                m = max(n, 0)                                   # the count is stored; only n entries
                ids = [tsave_get(bt, 13 * k + i) for i in range(m)]   # are rewritten
                bt.cur_targets = [bt.actors.get(v) if v >= 0 else None for v in ids]
                bt.cur_stale = stale or any(x is not None for x in old[m:])
        elif op == 0x50:                                        # MOVE
            _move(bt, code, pc, a)
            nxt = pc + 7
        elif op == 0x51:
            nxt = pc + 4
        elif op == 0x52:                                        # MOVE_WAIT
            bt.wait_flags |= 4
            fr['pc'] = pc + 1
            return 1
        elif op == 0x53:                                        # SET_POS
            _set_pos(bt, code, pc, a)
            nxt = pc + 6
        elif op in (0x64, 0x65):                                # ACTION / ACTION_RANDOM
            if op == 0x64:
                typ, ident = code[pc + 1], _w(code, pc + 2)
                nxt = pc + 4
            else:
                n = code[pc + 1]
                if n == 0:
                    pc += 2
                    continue
                typ, ident = _pick_random_action(bt, code, pc, n)
                nxt = pc + 2 + 4 * n
            ok = call(bt, 'BSC_SetAction', AC.bsc_set_action, bt, typ, ident)
            if ok & 1:
                ret = 1
                bt.frames[bt.script_top]['pc'] = nxt
                return ret
        elif op == 0x66:                                        # ATTACK_EFFECT
            bt.evp_on, bt.evp_a, bt.evp_b, bt.evp_c = 1, code[pc + 1] + 1, _w(code, pc + 2), code[pc + 4]
            nxt = pc + 5
        elif op == 0x67:                                        # ATTACK_EFFECT_CLEAR
            bt.evp_on = 0
        elif op == 0x68:                                        # COMMAND
            if a is None:
                nxt = pc + 2
            else:
                bt.msg_on = 0
                while a.b[0x504]:
                    call(bt, 'ResetAction', DE.reset_action, bt, a)
                call(bt, 'SetCommand', AU.set_command, bt, a, code[pc + 1])
                a.set32(0xbc, (a.result & 0xffcfffff) | 0x100000)
                return pop()
        elif op == 0x69:                                        # CLEAR_COMMAND
            if a is not None:
                call(bt, 'ClearCommand', DE.clear_command, bt, a)
                call(bt, 'ClsChrGuard', DE.cls_chr_guard, bt, a)
                act = a.act
                if act >> 2 & 1:
                    a.b[0x204:0x20c] = bytes(8)
                    act &= 0xfffffffb
                    a.set32(0xc0, act)
                    bt.hook('ClsWaitEffect')
                    act = a.act
                act2 = act
                if act >> 3 & 1:
                    a.b[0x20c:0x214] = bytes(8)
                    act2 = act & 0xfffffff7
                    a.set32(0xc0, act2)
                if act >> 4 & 1:
                    a.b[0x214:0x21c] = bytes(8)
                    a.set32(0xc0, act2 & 0xffffffef)
                call(bt, 'InitATBWait', ST.init_atb_wait, bt, a)
        elif op == 0x6e:                                        # ATTACK
            n = SA.bsc_attack(bt, a, code[pc:pc + 16], lambda k: var(bt, k),
                              lambda bank, key, s: get_value(bt, bank, key, s),
                              fr['sel'] if 0 <= fr['sel'] < 13 else fr['sel'])
            nxt = pc + n
        elif op == 0x6f:                                        # POWER
            ind, v = code[pc + 1], _w(code, pc + 2)
            if ind == 1:
                v = var(bt, v)
            nxt = pc + 4
            if a is not None:
                a.set32(0xa8, v)
        elif op == 0x70:                                        # POWER_RESET
            if a is not None:
                a.set32(0xa8, 100)
        elif op == 0x71:                                        # ATTACK_MODS
            el, race, st = code[pc + 1], code[pc + 2], _w(code, pc + 3)
            nxt = pc + 5
            if a is not None:
                a.set32(0xac, el)
                a.set32(0xb0, race)
                call(bt, 'BSC_SetAttackStatus', SA.bsc_set_attack_status, a, st)
                bt.bsc_x81c8 = st
        elif op == 0x72:                                        # ATTACK_MODS_CLEAR
            if a is not None:
                a.set32(0xac, 0)
                a.set32(0xb0, 0)
                a.set32(0xb8, a.state & 0xffff1fff)
                a.set32(0xc0, a.act & 0xfffb071f)
            bt.bsc_x81c8 = 0
        elif op == 0xd2:                                        # PAL_FADE
            bt.hook('BSC_SetPaletteFade')
            nxt = pc + 6
        elif op in (0xdc, 0xdd):                                # SHOW / HIDE
            _show(bt, code[pc + 1], op == 0xdc, a, fr)
            nxt = pc + 2
        elif op == 0xe6:                                        # ACTOR_ORDER (object draw order)
            nxt = pc + 2
        elif op in (0xf0, 0xf2):                                # BATTLE_END / BATTLE_PHASE_5
            bt.phase_timer = bt.phase_timer2 = 0
            bt.phase, bt.phase_step = (6 if op == 0xf0 else 5), 0
            fr['pc'] = pc + 1
            return ret
        elif op == 0xf1:                                        # SCENE_4
            bt.main_state = 4
            fr['pc'] = pc + 1
            return ret
        elif op == 0xf5:                                        # DAMAGE_PHASE
            n = len(bt.targets)
            cur = []
            for i, x in enumerate(bt.targets):
                if deref(x, 'DAMAGE_PHASE: NULL target').result >> 2 & 1:
                    x = bt.alt_targets[i] if i < len(bt.alt_targets) else None
                cur.append(x)
            bt.cur_targets = cur if n > 0 else []
            bt.dmg_phase_hold = bt.dmg_wait_force
            bt.dmg_phase = 1
            fr['pc'] = pc + 1
            return 1
        elif op == 0xf6:                                        # APPLY
            if bt.script_hold == 0:
                bt.apply_pending, bt.apply_flag = 1, 0
            fr['pc'] = pc + 1
            return 1
        elif op == 0xf7:
            bt.script_display = 1
        elif op in (0xfa, 0xfb, 0xfc):                          # EVENT_START
            on, rev = op != 0xfc, op == 0xfb
            which = code[pc + 1]
            if which == 0:
                set_event_start_param(bt, a, on, rev)
            else:
                for x in _selector(bt, which):
                    set_event_start_param(bt, x, on, rev)
            nxt = pc + 2
        elif op == 0xfd:                                        # OPEN_MENU
            o = bt.actors[fr['owner']]
            call(bt, 'AddMenuQueue', SC.add_menu_queue, bt, o)
            o.or32(0xbc, 0x80000)
            fr['pc'] = pc + 1
            return ret
        elif op in (0xfe, 0xff):                                # END_TURN / END_ACTION
            owner = bt.actors[fr['owner']]
            DE.end_action(bt, fr['bank'], fr['mode'], owner, clear_turns=(op == 0xfe))
            return 0
        else:                                                   # unknown: the frame ends
            return pop()
        if not cont or nxt == 0:
            bt.frames[bt.script_top]['pc'] = nxt
            return ret
        pc = nxt


def _if(bt: Battle, code, pc: int) -> int:
    """IF (0x09): returns the next pc — condition true → past the else-offset word, false →
    the else target (word-relative)."""
    sub = code[pc + 1]
    fr = _frame(bt)
    res = False
    if sub == 0:
        bank, key, inv, clr = code[pc + 2], _w(code, pc + 3), code[pc + 5], code[pc + 6]
        v = get_flag(bt, bank, key)
        res = (inv != 0) != bool(v)
        if clr:
            set_flag(bt, bank, key, False)
        q = pc + 7
    elif sub == 1:
        ab, ak, cmp, bb, bk = code[pc + 2], _l(code, pc + 3), code[pc + 7], code[pc + 8], _l(code, pc + 9)
        x = get_value(bt, ab, ak)
        y = get_value(bt, bb, bk)
        res = {0: x == y, 1: x != y, 2: x < y, 3: x <= y, 4: x > y, 5: x >= y}.get(cmp, False)
        q = pc + 13
    elif sub == 2:
        field, mask, mode, clr = code[pc + 2], _l(code, pc + 3) & MASK, code[pc + 7], code[pc + 8]
        st = get_status(bt, field)
        if mode == 2:
            res = (mask & st) == 0
        elif mode == 1:
            res = (st & mask) != 0
        elif mode == 0:
            res = (mask & ~st & MASK) == 0
        if clr:
            set_status(bt, field, st & ~mask & MASK)
        q = pc + 9
    elif sub == 3:
        kind, ident = code[pc + 2], _w(code, pc + 3)
        q = pc + 5
        s = fr['sel']
        if 0 <= s <= 12:
            x = bt.actors[s]
            if kind == 2:
                res = x.i32(0x4f8) == 2 and ident == x.i32(0x4fc)
            elif kind == 1:
                res = ident == x.i32(0x4fc)
            elif kind == 0:
                res = ident == x.i32(0x4f8)
    elif sub == 4:
        kind, ind, ident = code[pc + 2], code[pc + 3], _w(code, pc + 4)
        if ind:
            ident = var(bt, ident)
        q = pc + 6
        x = call(bt, 'BSC_SearchCharacter', lambda: search_character(bt, kind, ident) or 0)
        res = bool(x) and bool(x.present)
    elif sub == 5:
        kind, ident = code[pc + 2], _w(code, pc + 3)
        q = pc + 5
        s = fr['sel']
        if 0 <= s <= 12 and bt.actors[s].i32(0x14) == 0 and kind in (0, 1):
            from .commands import is_ability_learn, is_magic_learn
            x = bt.actors[s]
            chara = deref(x.member, 'IF_LEARNED: player without MEMBER_STATUS').get(0x30, 'i8')
            if kind == 1:                                   # GameClass::IsMagicLearn(chara, id)
                res = is_magic_learn(bt, bt.member_record(chara), ident)
            else:                                           # GameClass::IsAbilityLearn(chara, id)
                res = is_ability_learn(bt, chara, ident)
    else:
        q = pc + 2
    if res:
        return q + 2
    return q + _w(code, q)


def _fade(bt: Battle, code, pc: int) -> None:
    w, ci, b3, b4, b5, b6 = code[pc + 1], code[pc + 2], code[pc + 3], code[pc + 4], code[pc + 5], code[pc + 6]
    if w == 2:
        bt.hook('SetBtlBgFadeEvent')
        return
    col = bt.color(ci)
    if w == 1:
        bt.fx2_bc = bt.fx2_c0 = b5
        bt.fx2_b8 = b4
        bt.fx2_b0 = col
        bt.fx2_b4 = b3
        bt.screen_fx2 = (bt.screen_fx2 | 7) if b6 else ((bt.screen_fx2 & 0xfffffff0) | 3)
        bt.fx2_ac = col
    elif w == 0:
        bt.fx1_64 = bt.fx1_68 = b5
        bt.fx1_60 = b4
        bt.fx1_58 = col
        bt.fx1_5c = b3
        bt.screen_fx1 = (bt.screen_fx1 | 7) if b6 else ((bt.screen_fx1 & 0xfffffff0) | 3)
        bt.fx1_54 = col


def _join_party(bt: Battle, chara: int) -> None:
    """JOIN_PARTY (0x3D): nothing when a present party member already is ``chara``; else the
    first absent party slot (< g_ActivePartyCount) becomes ``chara``: FieldClass::SetPartyMember,
    SetBtlPlayerParam, BC+0x7dfc += 1, ResetChrAction, +0x638 = 0, wait anim / status display /
    SetPlayerBasePos, the object placed at (x, y) with its move target at x + 272, MoveBasePos
    (speed 12) and InitATBWait.  No free slot → nothing.  ARM (kind ``ai``)."""
    from . import action as AC
    from . import derive as DV
    n = bt.party_count
    if n < 1:
        return
    for s in range(n):
        x = bt.actors.get(s)
        if x is not None and x.present and x.i32(0x10) == chara:
            return
    for s in range(n):
        x = bt.actors.get(s)
        if x is None or x.present:
            continue
        bt.hook('FieldClass::SetPartyMember', x.party_slot, chara)
        call(bt, 'SetBtlPlayerParam', DV.set_btl_player_param, bt, x, chara)
        bt.party_joins = s32(bt.party_joins + 1)
        bt.hook('ResetChrAction')
        x.set32(0x638, 0)
        bt.hook('SetChrWaitAnim')
        bt.hook('SetChrStatusNoDisp')
        bt.hook('SetPlayerBasePos')
        px, py = AU._f32(x.i32(0x63c)), AU._f32(x.i32(0x640))
        object.__setattr__(x, 'obj_pos', [px, py, AU._f32(s32(x.i32(0x63c) + 0x110)), py])
        call(bt, 'MoveBasePos', AC.move_base_pos, bt, x, 0xc, True)
        call(bt, 'InitATBWait', ST.init_atb_wait, bt, x)
        return


def _role(bt: Battle, idx: int, what: str) -> Btlact:
    """The frame's role actor ``BC + idx*0x840 + 0x1a8`` — unchecked in the original, so an
    index outside 0..12 reads other BattleClass memory (not modelled)."""
    if not 0 <= idx <= 12 or bt.actors.get(idx) is None:
        raise NotImplementedError(f'{what}: role index {idx} outside the actor table')
    return bt.actors[idx]


def _effect(bt: Battle, code, pc: int, fr) -> None:
    kind, only_hit, eff = code[pc + 1], code[pc + 2], code[pc + 3]
    a1 = _role(bt, fr['a1'], 'EFFECT a1')
    call(bt, 'SetUseWeaponParam', MG.set_use_weapon_param, bt, a1, a1.i32(0x174))
    if kind == 0:
        if only_hit == 0 or (_role(bt, fr['a2'], 'EFFECT a2').get(0xbc, 'u16') & 0x3f0):
            bt.hook('BSC_SetEffect')
    elif kind == 1:
        for x in list(bt.cur_targets):
            if only_hit == 0 or (deref(x, 'EFFECT: target').get(0xbc, 'u16') & 0x3f0):
                bt.hook('BSC_SetEffect')
    del eff


def _enemy_model(bt: Battle, code, pc: int, a) -> Optional[int]:
    """ENEMY_MODEL (0x35): the selected monster changes model and plays the transform action
    (0x15, step 0 or 100); returns the pc to yield at, or None to continue."""
    if a is None or a.i32(0x14) != 1:
        return None
    a.or32(0xbc, 0x4000)
    if not a.present:
        return pc + 5
    bt.hook('SetBtlEnemyModel')
    from . import action as AC
    if a.i32(0x608) < 1:
        call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x15)
    else:
        call(bt, 'SetPlayAction', AC.set_play_action, bt, a, 0x15)
    a.set32(0x510 + 0x20 * a.i32(0x608), 0 if code[pc + 4] else 100)
    a.set32(0xbc, a.result & 0xffffbfff)
    return pc + 5


def _move(bt: Battle, code, pc: int, a) -> None:
    from . import action as AC
    kind, dx, dy, speed = code[pc + 1], _w(code, pc + 2), _w(code, pc + 4), code[pc + 6]
    if a is None or kind > 3:
        return
    if kind == 1:
        call(bt, 'MoveBasePos', AC.move_base_pos, bt, a, speed, True)
        return
    if kind == 2:
        bt.hook('MoveActionPos')
        return
    if a.obj_pos is None:
        return
    x = (a.obj_pos[0] + dx) if kind == 0 else float(dx)
    y = (a.obj_pos[1] + dy) if kind == 0 else float(dy)
    x, y = AC._f32(x), AC._f32(y)
    a.obj_pos[0], a.obj_pos[1] = x, y
    AC.move_pos(bt, a)
    if a.i32(0x14) == 1:
        a.set32(0x63c, int(x))
        a.set32(0x640, int(y))


def _set_pos(bt: Battle, code, pc: int, a) -> None:
    from . import action as AC
    kind, dx, dy = code[pc + 1], _w(code, pc + 2), _w(code, pc + 4)
    if a is None:
        return
    if kind == 0:
        cx, cy = (a.obj_pos[2], a.obj_pos[3]) if a.obj_pos is not None else (0.0, 0.0)
        a.set32(0x63c, int(AC._f32(cx + dx)))
        a.set32(0x640, int(AC._f32(cy + dy)))
    elif kind == 1:
        a.set32(0x640, s32(a.party_slot * 0x2a + 0x50))
        bt.hook('SetPlayerBasePos')
        a.set32(0x63c, s32(a.i32(0x63c) + dx))
        a.set32(0x640, s32(a.i32(0x640) + dy))
    elif kind == 2:
        a.set32(0x63c, dx)
        a.set32(0x640, dy)
    if a.obj_pos is not None:
        a.obj_pos[0], a.obj_pos[1] = float(a.i32(0x63c)), float(a.i32(0x640))


def _show(bt: Battle, which: int, on: bool, a, fr) -> None:
    v = 1 if on else 0
    if which == 0:
        s = fr['sel']
        if not 0 <= s <= 12:
            raise __import__('ffd.battle.actor', fromlist=['OriginalNullDeref']).OriginalNullDeref(
                'SHOW/HIDE selector 0 with no selected actor')
        x = bt.actors[s]
        if x.present:
            object.__setattr__(x, 'obj_visible', v)
        return
    if which == 3:
        for x in list(bt.cur_targets):
            x = deref(x, 'SHOW/HIDE: resolved target')
            if x.present:
                object.__setattr__(x, 'obj_visible', v)
        return
    for x in _selector(bt, which):
        if x is not None and x.present:
            object.__setattr__(x, 'obj_visible', v)
