"""Field ↔ battle hand-over — the field side of a battle (entry and return).

Reference model of the original Android routines (``fx:N`` = line of the decompile;
spec ``docs/formats/battle_resolution.md`` §8.20, contract
``docs/development/contract_battle_handover.md``):

* ``FieldClass::GetReferenceBattle(target, type, index)`` fx:122393 — script reference
  target 8.  Types 0–2 read **bank-0 variables** (FieldClass+0xe7ac, one word each) whose
  indices are bytes of the system descriptor at ``*(GameClass+0x44c90)``: type 0 index 0 →
  byte +0x2e, index 1 → +0x2d, index 2 (and type 2, any index) → +0x2c; type 1 index 1..3 →
  +0x29..+0x2b, index 0 → the three packed ``v29 | v2a << 8 | v2b << 20``.  Type 3 = the
  last battle's outcome from BattleClass+0x7dec (bit10 escaped → 2, else bit9 clear → 1 won,
  bit9 set → 0).  Anything else → 0 (a debug print).
* ``FieldClass::ScriptEncount(op)`` fx:107773 — event op 0x50 StartBattle: seven
  (indirect u8, BE u16) operands, an indirect one read from **bank-2 variables**
  (FieldClass+0xe9ac, ``GetReferenceIndex``), into the script work area
  (``GetScriptWorkParams``: FieldClass+0xf46c, 10 words zeroed); InitDropData; the
  encounter words BC+0x7dc4..+0x7ddc / +0x7de8; InitAppearEnemy; LoadFormation.
* ``BattleClass::LoadFormation(id)`` fx:93160 — the ``form.bin`` record of bank
  ``GameClass+0x19fe0`` (= variable 5:0): Auto-off byte, battle script, ≤ 8 monsters, an
  optional party-placement table (``createArray2D``; only column 0 is initialised).
* ``FieldClass::ModeBattlePause()`` fx:100056 — the field modes 0x40000..0x41000 around a
  battle: encounter effect, the request for game mode 4 (``SetWipe(4, 3, 3)``), the return
  mode 3, the wait while the game is in mode 4, and the reload of the current map
  (``SetMapChange(3, map, −1, 0, 0, 0, reload, no wipe)`` → field mode 0x10003) with a
  ``battle_end`` trigger (type 8).

HIGH (ARM, ``tools/handover_oracle.py``: families ``getref`` / ``encount`` / ``pause``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

#: FieldClass word arrays (``GetVariable`` banks): bank 0 at +0xe7ac (128 words), bank 2 at
#: +0xe9ac (32 words; the indirect-operand bank) — layout in ``ffd.field.vm_vars``.  The
#: ``words`` lists below start at +0xe7ac (bank 2 = words 128..159).
VARS_OFF, BANK2 = 0xe7ac, 128
#: ScriptEncount's forced initiative (operand 3 = 1..3) → start flags (DAT_00418f94)
INITIATIVE = (1, 2, 4)
#: field modes of ModeBattlePause (FieldClass+0xc18)
BP_INIT, BP_INIT2, BP_FADE, BP_TO_BATTLE, BP_MAIN, BP_END = \
    0x40000, 0x40001, 0x40002, 0x40004, 0x40100, 0x41000
#: SetMapChange type 3 → field mode 0x10003 (init_reload)
MODE_RELOAD = 0x10003
#: AddTrigger type of the return ("battle_end"); the trigger queue holds 0x20
TRIGGER_BATTLE_END, TRIGGER_MAX = 8, 0x20


def _u32(v: int) -> int:
    return v & 0xFFFFFFFF


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def get_buff_to_word(buf: bytes, off: int) -> int:
    """GetBuffToWord fx:61026 (and GameClass::GetBuffToWord): big-endian, the high byte
    a **signed** char — 0x8000..0xffff come back negative."""
    return struct.unpack_from('>h', buf, off)[0]


# ------------------------------------------------------------ references ----
def get_reference_battle(words, desc: bytes, result_word: int, type_: int, index: int) -> int:
    """FieldClass::GetReferenceBattle fx:122393 (the ``target`` argument is only printed).
    ``words`` = the FieldClass words from +0xe7ac, ``desc`` = the system descriptor bytes,
    ``result_word`` = BattleClass+0x7dec.  Returns the uint the original returns."""
    def var(k):
        return _u32(words[desc[k]])
    if type_ == 0:
        if index == 2:
            return var(0x2c)
        if index == 1:
            return var(0x2d)
        if index == 0:
            return var(0x2e)
        return 0
    if type_ == 2:
        return var(0x2c)
    if type_ == 1:
        if index == 0:
            return _u32(var(0x29) | var(0x2b) << 20 | var(0x2a) << 8)
        if index in (1, 2, 3):
            return var(0x28 + index)
        return 0
    if type_ == 3:
        r = (~(result_word >> 9)) & 1
        return 2 if result_word & 0x400 else r
    return 0


def reference_index(words, indirect: bool, value: int) -> int:
    """FieldClass::GetReferenceIndex fx:120980: an indirect operand is bank-2 variable
    ``value`` (FieldClass+0xe9ac + 4·value)."""
    return _s32(words[BANK2 + value]) if indirect else value


# -------------------------------------------------------------- form.bin ----
@dataclass
class Formation:
    """What BattleClass::LoadFormation leaves (``found`` False: an empty record offset —
    only the monster list is cleared; the script and the Auto toggle keep their values)."""
    fid: int
    found: bool = False
    auto_off: bool = False                       # record byte 0 → BC+0x6e35 = 0
    script: int = 0                              # BC+0x8bc0 (s16)
    enemies: list = field(default_factory=list)  # BC+0x6cf0: (id, x, y, flags), ≤ 8 kept
    party: list | None = None                    # BC+0x8bb8: per party slot [chara, param]


def load_formation(buf: bytes, bank: int, fid: int, party_count: int) -> Formation:
    """BattleClass::LoadFormation fx:93160 on a ``form.bin`` image: the section of ``bank``
    (LE u32 at 4 + 4·bank), the record offset at section + 2·id (``GetBuffToWord``: BE,
    sign-extended; 0 = none), then the
    record (``ffd.formats.form_bin``).  A party-placement table starts every slot at chara −1
    with an **uninitialised** column 1 (0 on a fresh heap); an entry for slot ≥ the party
    count writes through a wild pointer (the model refuses it)."""
    f = Formation(fid)
    sec = struct.unpack_from('<i', buf, 4 + 4 * bank)[0]
    off = get_buff_to_word(buf, sec + 2 * fid)
    if off == 0:
        return f
    p = sec + off
    f.found = True
    f.auto_off = buf[p] != 0
    f.script = struct.unpack_from('>h', buf, p + 1)[0]
    n = buf[p + 3]
    p += 4
    for _ in range(n):
        eid, x, y = struct.unpack_from('>hhh', buf, p)
        if len(f.enemies) < 8:
            f.enemies.append((eid, x, y, buf[p + 6]))
        p += 7
    m = buf[p]
    p += 1
    if m:
        f.party = [[-1, 0] for _ in range(max(0, party_count))]
        for _ in range(m):
            slot, chara = buf[p], buf[p + 1]
            if slot >= party_count:
                raise ValueError('LoadFormation: party entry for a slot beyond the party '
                                 '(the original writes through a wild pointer)')
            f.party[slot][0] = chara
            f.party[slot][1] = struct.unpack_from('>h', buf, p + 2)[0]
            p += 4
    return f


# -------------------------------------------------------- ScriptEncount ----
@dataclass
class Encounter:
    """The result of event op 0x50 (FieldClass::ScriptEncount)."""
    params: list                     # the 7 resolved operands (script work area words 0..6)
    formation_id: int = 0            # BC+0x7dc4 (GC+0x4cb44)
    bg: int = 0                      # BC+0x7dc8
    bg_variant: int = 0              # BC+0x7dcc
    bgm: int = 0                     # BC+0x7dd0
    encounter_flags: int = 0         # BC+0x7dd4: bit1 defeat allowed, bit2 keep BGM, bit3 var
    start_flags: int = 0             # BC+0x7de8: bits0..2 initiative, bit3 var, bit4 no escape
    formation: Formation | None = None


def script_encount(words, desc: bytes, result_word: int, op: bytes, form_buf: bytes,
                   bank: int, party_count: int) -> Encounter:
    """FieldClass::ScriptEncount fx:107773 (``op`` = the 22-byte op 0x50 packet)."""
    p = [reference_index(words, op[1 + 3 * k] != 0, get_buff_to_word(op, 2 + 3 * k))
         for k in range(7)]
    e = Encounter(params=p)
    e.bg, e.bg_variant, e.bgm = p[1], p[2], p[4]
    if not p[6] & 1:
        e.start_flags |= 0x10
    if p[6] >> 1 & 1:
        e.encounter_flags |= 2
    if p[4] == p[5]:
        e.encounter_flags |= 4
    if get_reference_battle(words, desc, result_word, 0, 2) == 1:
        e.start_flags |= 8
        e.encounter_flags |= 8
    e.formation_id = p[0]
    if _u32(p[3] - 1) < 3:
        e.start_flags |= INITIATIVE[p[3] - 1]
    e.formation = load_formation(form_buf, bank, p[0], party_count)
    return e


def apply_encounter(bt, e: Encounter) -> None:
    """Hand an encounter to the battle model (``ffd.battle.actor.Battle``) the way
    ScriptEncount leaves BattleClass for InitBtl: drop data cleared, the flags, BGM and
    formation set (a formation id without a record keeps the script / Auto toggle)."""
    from ffd.battle import start as STT
    STT.init_drop_data(bt)
    bt.encounter_flags = e.encounter_flags
    bt.start_flags = e.start_flags
    bt.battle_bgm = e.bgm
    f = e.formation
    bt.formation = [list(x) for x in f.enemies]
    if f.found:
        if f.auto_off:
            bt.auto_on = 0
        bt.formation_script = f.script
        if f.party is not None:
            bt.formation_party = [list(r) for r in f.party]


# ------------------------------------------------------ ModeBattlePause ----
@dataclass
class Pause:
    """The FieldClass / GameClass words ModeBattlePause reads and writes.  The encounter
    effect is an MtxEfcCtrl in a doubly linked list (+8 next, +0x10 prev, +0x18 alive) of
    the effect manager (``GetEfcManager``: [0] head, [1] tail, [2] free list); links are
    names ('E' the effect, 'P' / 'N' its neighbours, 'F' the free-list head) or None."""
    mode: int                        # FC+0xc18
    next_mode: int = 0               # FC+0xc20
    next_param: int = 0              # FC+0xc2c
    efc_type: int = 0                # FC+0xfb8c (2 → effect 0x2c, 3 → 0x2d)
    efc_frame: int = 0               # FC+0xfb90
    efc_frames: int = 0              # FC+0xfb94
    efc: bool = False                # FC+0xfba8 != 0
    map_id: int = 0                  # FC+0xdc10
    return_map: int = 0              # FC+0xdc14
    triggers: list = field(default_factory=list)   # FC+0xf2cc count, +0xf2d0 u64 types
    game_mode: int = 3               # GC+0x175f8
    req_mode: int = 0                # GC+0x17600
    req_flag: int = 0                # GC+0x17604 (byte)
    return_mode: int = 0             # GC+0x17608
    encounter_busy: int = 0          # GC+0x169c8 (byte)
    play: int | None = None          # EffectPlay's effect: its +0x50 frame count (None = NULL)
    efc_bytes: dict = field(default_factory=dict)  # efc +0x18 alive, +0x19
    links: dict = field(default_factory=dict)      # ('E', 'next'/'prev') / ('mgr', 0..2)
    map_change: tuple | None = None  # FC+0xc50..+0xc64 (map, layer, x, y, dir, reload)
    hooks: list = field(default_factory=list)


def _next(st: Pause, mode: int) -> None:
    st.next_mode, st.next_param = mode, 0


def mode_battle_pause(st: Pause) -> None:
    """One frame of FieldClass::ModeBattlePause fx:100056."""
    m = st.mode
    if m == BP_INIT:
        st.efc_frame = 0
        _next(st, BP_INIT2)
        st.encounter_busy = 1
        if st.efc_frame < st.efc_frames and st.efc_type in (2, 3):
            eid = 0x2d if st.efc_type == 3 else 0x2c
            st.hooks.append(('BattleClass::EffectPlay', 6, eid))
            if st.play is not None:
                st.efc_bytes[0x19] = 0
                st.efc = True
                st.efc_frames = st.play
        return
    if m == BP_INIT2:
        if st.efc_frame < st.efc_frames:
            st.hooks.append(('SoundCtrlClass::ReserveSE2', 8))      # GetVariable(5, 1) = 1
            _next(st, BP_FADE)
        else:
            _next(st, BP_TO_BATTLE)
        return
    if m == BP_FADE:
        st.hooks.append(('MtxEfcEventCtrl::Initialize',))
        st.efc_frame = _s32(st.efc_frame + 1)
        if st.efc:
            st.hooks.append(('MtxEfcCtrl::Exec',))
        if st.efc_frame < st.efc_frames:
            return
        _next(st, BP_TO_BATTLE)
        return
    if m == BP_TO_BATTLE:
        if st.efc:
            st.hooks.append(('GetEfcManager',))
            if st.efc_bytes.get(0x18, 0):
                L = st.links
                nxt, prv = L.get(('E', 'next')), L.get(('E', 'prev'))
                if L.get(('mgr', 1)) == 'E':
                    L[('mgr', 1)] = prv
                if L.get(('mgr', 0)) == 'E':
                    L[('mgr', 0)] = nxt
                if prv is not None:
                    L[(prv, 'next')] = nxt
                if nxt is not None:
                    L[(nxt, 'prev')] = prv
                st.hooks += [('MtxEfcCtrl::Finalize',), ('MtxEfcCtrl::Initialize',)]
                L[('E', 'prev')] = None
                L[('E', 'next')] = L.get(('mgr', 2))
                L[('mgr', 2)] = 'E'
            st.efc = False
        st.req_mode, st.req_flag = 4, 1                            # SetWipe(4, 3, 3)
        st.return_mode = 3
        st.return_map = st.map_id
        _next(st, BP_MAIN)
        return
    if m == BP_MAIN:
        if st.game_mode == 4:
            return
        _next(st, BP_END)
        return
    if m == BP_END:
        st.map_change = (st.return_map, -1, 0, 0, 0, 1)
        if st.game_mode != 3:
            st.hooks.append(('GameClass::ModeChange', 3))
        _next(st, MODE_RELOAD)
        if len(st.triggers) < TRIGGER_MAX:
            st.triggers.append(TRIGGER_BATTLE_END)
        return
