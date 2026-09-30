"""The field event scheduler: how the original runs events frame by frame.

Reference model of the original Android routines (``fx:N`` = line of the decompile
``Decomp/Functions/libjniproxy_c.c``; spec ``docs/formats/events.md`` "Event scheduler"):

* ``FieldClass::MoveEvent()`` fx:125184 — one pass over every event, map events first, then
  the common events; stops as soon as a field-mode change of another family is pending;
* ``FieldClass::MoveEvent(int, bool)`` fx:125217 — start check, then the event's record
  loop (states 0..5);
* ``FieldClass::MoveEventScript(int*)`` fx:125330 — one command through ``MoveScript`` and the
  script-frame requests (jump, call, wait, next field mode);
* ``FieldClass::MoveWait`` / ``UpdateWait`` fx:111817 / 111921 — the wait kinds and the
  triggers that end them;
* ``FieldClass::CheckStartEvent`` fx:124623, ``CheckEventAppear`` fx:123598,
  ``CheckRangeEvent`` fx:101221, ``UpdateEventAppear`` fx:123900, ``MoveTimer`` fx:118497,
  ``PushEventInfo`` / ``PopEventInfo`` fx:124529 / 124601, ``AddTrigger`` fx:100506.
* the engine-called commons (``events.md`` "Commons the engine calls"): ``CallCommonEvent``
  fx:124820, ``GetResultCommonEvent`` fx:124861, ``CheckResultCommonEvent`` fx:123117,
  ``ExecuteCommonEvent`` fx:124790, ``IsSaveEnabled`` fx:123083, ``IsDiseaseDamageEnabled``
  fx:123147, ``CallItemEvent`` fx:124737, ``GetPassFlagsOfControl`` fx:103788.

Every event (map or common) owns a **record stack** of 10 slots of 7 words
(``R_*`` below), a **wait record** (index, kind, value) and shares one **trigger queue** of 32
(type, parameter) pairs.  Ops never jump or wait themselves; they fill the script frame at
FieldClass+0xf428 and ``MoveEventScript`` acts on it.

The commands run through a caller-supplied ``run_op(sched, op, frame)`` (the verified op
models; ``tools/event_oracle.py`` wires them).  HIGH (ARM, ``tools/event_oracle.py``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

# ---------------------------------------------------------------- FieldClass offsets ----
TIMER_FLAGS, TIMER, TIMER_SUB = 0x0, 0x4, 0x8
MODE, PREV_MODE, NEXT_MODE, MODE_COUNT, MODE_PARAM, NEXT_PARAM = 0xc18, 0xc1c, 0xc20, 0xc24, 0xc28, 0xc2c
CHARAS, CHARA_SIZE, N_CHARAS = 0xc68, 200, 64
CH_ID, CH_FLAGS, CH_ACTION, CH_ACTION_STATE = 0x0, 0x48, 0x70, 0x74
SELECT_RESULTS = 0x3ac               # FC+0x3ac + 8·n: the value a finished selection returns
START_DISABLED = 0xdc35              # byte: no event starts while set
SPECIAL5, SPECIAL7 = 0xe468, 0xe46c  # bank-5 specials 5 and 7 (count down each frame)
TRIG_COUNT, TRIG_BASE, TRIG_MAX = 0xf2cc, 0xf2d0, 32
FRAME, FRAME_WORDS = 0xf428, 17
OBSERVE = 0xf494                     # which appear slots some event uses (bit per slot)
TIMER_MAX = 0x5f                     # field_constant.dat long: the script timer's maximum

STACK_DEPTH = 10
R_ACTIVE, R_ROOT, R_COMMON, R_STATE, R_PARALLEL, R_EVENT, R_LINE = range(7)
(ST_NEW, ST_RUN, ST_WAIT_REQ, ST_WAITING, ST_CALL, ST_END) = range(6)

#: boot conditions (header byte 8), as the binary names them
BOOT_NAMES = ('call_only', 'select', 'active_hit', 'passive_hit', 'auto', 'parallel',
              'range_in_trigger', 'range_in_always', 'range_in_select')
#: trigger types, as the binary names them (0x22 / 0x23: scene-pause end / BGM stopped)
TRIGGER_NAMES = ('none', 'wait_end', 'key_push', 'key_trigger', 'fade_end', 'fade_out_end',
                 'fade_in_end', 'select_end', 'battle_end', 'message_end', 'sentence_end',
                 'connect_end', 'bgm_fade_end', 'flash_end', 'palette_end', 'shake_end',
                 'effect_end', 'over_effect_end', 'empty', 'player_move_end', 'actor_move_end',
                 'actor_action_all_end', 'auto_move_end', 'control_move_end', 'oblique',
                 'active_hit', 'passive_hit', 'range_in_trigger', 'range_in_always',
                 'range_in_select', 'event_select', 'resume', 'menu_pause_end', 'map_zoom_end')
#: boot condition → the trigger type that starts it (CheckStartEvent)
BOOT_TRIGGER = {1: 0x1e, 2: 0x19, 3: 0x1a, 6: 0x1b, 7: 0x1c, 8: 0x1d}
#: wait kind → the trigger type that ends it (s_WaitTypeToTriggerTypes)
WAIT_TRIGGER = (36, 1, 2, 4, 7, 7, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 20, 21, 24, 32,
                33, 35, 34)
#: appear-block slots: flag, flag, variable, item, member, timer (s_AppearIndexMaxs + 1 each)
APPEAR_SIZES = (5, 5, 9, 3, 3, 6)
APPEAR_START = 9
#: ops after which MoveEventScript re-runs UpdateEventAppear, by observe-mask bits
OBSERVED_BY_OP = {0x03: 4, 0x6b: 4, 0x04: 3, 0x06: 0x20, 0x08: 8, 0x17: 0x10, 0x18: 0x10,
                  0x6f: 0x18, 0x71: 0x18}


def _u32(v):
    return v & 0xFFFFFFFF


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def buff_word(b, o):
    """GetBuffToWord: big-endian, sign-extended."""
    return struct.unpack_from('>h', b, o)[0]


def buff_long(b, o):
    return struct.unpack_from('>i', b, o)[0]


# GetPassFlagsOfControl(chara, 0): the direction asked when the caller passes none —
# the first held key of these (GameClass::KeyState masks), else 0.
CONTROL_KEYS = ((0x20004, 1), (0x80100, 2), (0x10010, 4), (0x40040, 8))


def control_direction(held):
    for key, d in CONTROL_KEYS:
        if key in held:
            return d
    return 0


class Event:
    """One loaded event: its 0x40-byte header copy and its commands (opcode first)."""

    def __init__(self, header: bytes, scripts):
        self.header = bytes(header).ljust(0x40, b'\0')[:0x40]
        self.scripts = [bytes(s) for s in scripts]

    @property
    def id(self):
        return buff_word(self.header, 0)

    @property
    def type(self):
        return self.header[7]

    @property
    def boot(self):
        return self.header[8]


class World:
    """What the scheduler reads outside FieldClass (GameClass lookups; the stubs of the
    oracle).  ``party_ids`` 5 slots, ``control_pos``, ``member_num``; ``items`` {id: (flag
    word at GameClass+0x25340 array, count at +0x25338 array)}; ``player`` (layer, x, y);
    ``player_move_end`` / ``key_select`` this frame; ``palette_busy`` / ``bgm_playing``."""

    def __init__(self, **kw):
        self.party_ids = kw.get('party_ids', [-1] * 5)
        self.control_pos = kw.get('control_pos', 0)
        self.member_num = kw.get('member_num', 0)
        self.items = {int(k): tuple(v) for k, v in kw.get('items', {}).items()}
        self.player = tuple(kw.get('player', (0, 0, 0)))
        self.player_move_end = kw.get('player_move_end', False)
        self.key_select = kw.get('key_select', False)
        self.palette_busy = kw.get('palette_busy', False)
        self.bgm_playing = kw.get('bgm_playing', False)
        self.timer_max = kw.get('timer_max', 0x7fffffff)

    def party_member_id(self, slot):
        return self.party_ids[slot] if 0 <= slot < 5 else -1


class Runaway(RuntimeError):
    """A script loops without waiting (the original hangs the frame too)."""


class Scheduler:
    """The event machine.  ``m`` = :class:`ffd.field.vm_vars.FieldMem` (FieldClass bytes:
    variables, flags, modes, frame, charas); ``events`` = map events then common events."""

    def __init__(self, m: VM.FieldMem, events, n_map: int, run_op, world: World = None):
        self.m = m
        self.events = list(events)
        self.n_map = n_map
        self.run_op = run_op
        self.world = world or World()
        n = len(self.events)
        self.slots = [[[0] * 7 for _ in range(STACK_DEPTH)] for _ in range(n)]
        self.counts = [0] * n
        self.waits = [[i, 0, 0] for i in range(n)]
        self.triggers = []
        self.hooks = []
        self.budget = None            # commands allowed per MoveEvent pass (None: unlimited)
        self._spent = 0

    # ------------------------------------------------------------ small helpers ----
    @property
    def n_total(self):
        return len(self.events)

    def fc8(self, off):
        return self.m.fc[off]

    def r(self, off):
        return _s32(self.m.r32(off))

    def w(self, off, v):
        self.m.w32(off, v)

    def print_(self, n=1):
        self.m.prints += n

    def frame(self):
        return [self.r(FRAME + 4 * k) for k in range(FRAME_WORDS)]

    def set_frame(self, words):
        for k, v in enumerate(words):
            self.w(FRAME + 4 * k, v)

    def clear_frame(self, registry=0):
        self.set_frame([-1, -1] + [0] * (FRAME_WORDS - 2))
        self.w(FRAME + 16, registry)

    def event_id(self, i):
        return self.events[i].id

    def event_index(self, eid):
        """EventIDToIndex: first event (map, then common) with this id, else −1."""
        for i, e in enumerate(self.events):
            if e.id == eid:
                return i
        return -1

    # ------------------------------------------------------------ field modes ----
    def is_update_next_main_mode(self):
        return (self.m.r32(NEXT_MODE) ^ self.m.r32(MODE)) >> 16 != 0

    def is_update_next_scene_change(self):
        if (self.m.r32(NEXT_MODE) ^ self.m.r32(MODE)) > 0xffff:
            return (self.m.r32(NEXT_MODE) & 0xffff0000) not in (0x30000, 0x50000, 0x60000)
        return False

    def set_next_mode(self, mode, param):
        self.w(NEXT_MODE, mode)
        self.w(NEXT_PARAM, param)
        self.print_(3)

    # ------------------------------------------------------------ triggers ----
    def add_trigger(self, t, p=0):
        if len(self.triggers) >= TRIG_MAX:
            self.print_()
            return
        self.triggers.append((t, _s32(p)))

    def check_trigger(self, t, p):
        return any(x == (t, p) for x in self.triggers)

    def clear_triggers(self):
        """MoveTrigger (and the same loop inlined in MoveMainProcess): empties the queue."""
        self.triggers.clear()

    def mirror_triggers(self):
        """Write the queue into FieldClass memory (count FC+0xf2cc, pairs from TRIG_BASE).
        The original removes entries from the end, so emptying the queue only drops the
        count: the entries stay in memory until overwritten."""
        self.m.w32(TRIG_COUNT, len(self.triggers))
        for k, (t, p) in enumerate(self.triggers):
            self.m.w32(TRIG_BASE + 8 * k, t)
            self.m.w32(TRIG_BASE + 8 * k + 4, p)

    # ------------------------------------------------------------ record stacks ----
    def push(self, root, state, parallel, event, line):
        n = self.counts[root]
        if n == STACK_DEPTH:
            self.print_(3)
            return
        rec = self.slots[root][n]
        rec[:] = [1, root, int(self.n_map <= event), state, parallel, event, line]
        self.counts[root] = n + 1

    def pop(self, root):
        n = self.counts[root]
        if n == 0:
            return None
        n -= 1
        self.counts[root] = n
        rec = self.slots[root][n]
        rec[R_ACTIVE] = 0
        return rec

    def is_root_active(self, i):
        return self.slots[i][0][R_ACTIVE] == 1

    def is_root_wait(self, i):
        return self.slots[i][0][R_STATE] == ST_WAITING or self.counts[i] > 1

    def sync_event_active(self):
        """CheckSyncEventActive: some event's bottom record is a live synchronous one."""
        return any(self.counts[i] > 0 and self.slots[i][0][R_PARALLEL] == 0
                   and self.slots[i][0][R_ACTIVE] == 1 for i in range(self.n_total))

    def event_active(self, eid):
        """CheckEventActive(id): a live record (any depth) runs an event with this id."""
        for i in range(self.n_total):
            for k in range(self.counts[i]):
                rec = self.slots[i][k]
                if rec[R_ACTIVE] == 1 and self.event_id(rec[R_EVENT]) == eid:
                    return True
        return False

    # ------------------------------------------------------------ appear ----
    def check_appear(self, header) -> bool:
        """CheckEventAppear: all present slots of the 31-byte block at header+9 hold."""
        m, off = self.m, APPEAR_START
        for k, size in enumerate(APPEAR_SIZES):
            if header[off]:
                if not self._slot(k, header, off):
                    return False
            off += size
        return True

    def _slot(self, k, h, off):
        m = self.m
        if k in (0, 1):
            bank, idx, want = h[off + 1], buff_word(h, off + 2), h[off + 4]
            q = VM._cdiv(idx, 32) if idx < 0 else idx >> 5
            if bank == 5:
                word = self.world_gc_flag5()
            elif bank in VM.FLAG_BASE:
                base, stride = VM.FLAG_BASE[bank]
                word = m.r32((base + m.page() * stride + 4 * q) & 0xFFFF) if stride else \
                    m.r32((base + 4 * q) & 0xFFFF)
            else:
                self.print_()
                word = 0
            bit = (word >> (idx & 31)) & 1
            return bit == int(want != 0)
        if k == 2:
            bank, idx, val, op = h[off + 1], buff_word(h, off + 2), buff_long(h, off + 4), h[off + 8]
            left = VM.get_variable(m, bank, idx)
            if op > 8:
                self.print_()
                return False
            return VM.check_condition(m, left, op, val)
        if k == 3:
            item = buff_word(h, off + 1)
            self.hooks.append(('GameClass::GetItemData', item))
            flag, count = self.world.items.get(item, (-1, 0))
            return flag != -1 and count > 0
        if k == 4:
            return self.appear_member(buff_word(h, off + 1))
        t, v, mode = self.r(TIMER), buff_long(h, off + 1), h[off + 5]
        return {0: v <= t < v + 15, 1: t < v or t >= v + 15, 2: t >= v + 15, 3: t < v,
                4: t >= v, 5: t <= v + 15}.get(mode, False)

    def world_gc_flag5(self):
        return self.m.gc.get(VM.GC_FLAG5, 0)

    def appear_member(self, mid):
        """CheckEventAppearMember: party slots 0..4, the controlled member, the member *count*
        (sic) and — with a print — 0."""
        w = self.world
        for u in range(8):
            if u < 5:
                v = w.party_member_id(u)
            elif u == 5:
                v = w.party_member_id(w.control_pos)
            elif u == 6:
                v = w.member_num
            else:
                self.print_()
                v = 0
            if v == mid:
                return True
        return False

    def chara_of(self, eid):
        for k in range(N_CHARAS):
            a = CHARAS + k * CHARA_SIZE
            if self.r(a + CH_ID) == eid:
                return a
        return None

    def update_event_appear(self):
        """UpdateEventAppear(): show / hide the chara of every chara event (type 0)."""
        for i, e in enumerate(self.events):
            ok = self.check_appear(e.header)
            if e.type == 0:
                a = self.chara_of(e.id)
                if a is None:
                    raise RuntimeError(f'event {e.id}: no chara (the original reads NULL)')
                shown = (0x4000 & ~self.m.r32(a + CH_FLAGS)) == 0
                if not ok and shown:
                    self.hooks.append(('FieldClass::SetCharaHide', e.id))
                elif ok and not shown:
                    self.hooks.append(('FieldClass::SetCharaAppear', e.id))

    # ------------------------------------------------------------ start ----
    def check_start(self, i) -> bool:
        if self.is_root_active(i):
            return False
        e = self.events[i]
        b = e.boot
        if b in (4, 5):
            j = self.event_index(e.id)       # the first event with this id decides (aliasing)
            return j >= 0 and self.check_appear(self.events[j].header)
        if b in BOOT_TRIGGER:
            return self.check_trigger(BOOT_TRIGGER[b], e.id)
        return False

    def start(self, i):
        """StartEvent / CallCommonEvent: push a fresh record (parallel iff boot 5)."""
        self.push(i, ST_NEW, int(self.events[i].boot == 5), i, 0)

    # ------------------------------------------------------------ engine calls ----
    def call_common(self, eid):
        """CallCommonEvent(id): push a fresh record on that event's own stack — on top of
        whatever it is already running (no active check)."""
        i = self.event_index(eid)
        if i < 0:
            raise RuntimeError('unknown common event: the original pushes on stack -1')
        self.start(i)
        return i

    def run_common(self, eid):
        """GetResultCommonEvent / CheckResultCommonEvent / ExecuteCommonEvent: CallCommonEvent,
        then MoveEvent(i, sync=true) at once — the event runs inside the engine call until it
        waits or ends (a waiting record stays on its stack and the normal pass resumes it; an
        auto / parallel common whose conditions hold is pushed a second time by that
        MoveEvent).  Returns bank-2 variable 0, which the callers read as the result
        (CheckResult / IsSaveEnabled / IsDiseaseDamageEnabled: ``== 1``)."""
        i = self.call_common(eid)
        self.move_event(i, True)
        return _s32(self.m.r32(VM.VAR_BASE[2][0]))

    def check_result_common(self, eid):
        return self.run_common(eid) == 1

    @staticmethod
    def engine_common_id(fc, const, k):
        """The engine's own commons: field_constant.dat word 0x0c (through FC+0xfbc0) | byte k
        (through GameClass+0x44c90 — the same file in the game): 0x1c pass flags, 0x1d save,
        0x21 poison damage, 0x18 / 0x17 item use."""
        return buff_word(fc, 0xc) | const[k]

    def is_save_enabled(self, fc, const):
        return self.check_result_common(self.engine_common_id(fc, const, 0x1d))

    def is_disease_damage_enabled(self, fc, const):
        return self.check_result_common(self.engine_common_id(fc, const, 0x21))

    def pass_flags_of_control(self, raw, fc, const):
        """GetPassFlagsOfControl, after GetPassFlags(chara, layer, x, y, dir) returned ``raw``:
        the common [0x1c] runs (GetResultCommonEvent) and its result R masks the low four
        pass bits into the high nibble: ``raw | (raw & ~R & 0xf) << 4``."""
        r = self.run_common(self.engine_common_id(fc, const, 0x1c))
        return _u32(raw | (raw & ~r & 0xf) << 4)

    def call_item_event(self, item, fc, const):
        """CallItemEvent(item): flag 0:[const 0x23] and flag 0:([const 0x25] + item) set; the
        common [0x18] runs at once; then the common [0x17] is only *pushed* (the normal pass
        runs it)."""
        VM.set_flag(self.m, 0, const[0x23], True)
        VM.set_flag(self.m, 0, const[0x25] + item, True)
        self.run_common(self.engine_common_id(fc, const, 0x18))
        self.call_common(self.engine_common_id(fc, const, 0x17))

    # ------------------------------------------------------------ waits ----
    def update_wait(self, wi):
        k = wi[1]
        if k in (1, 0xb):
            v = wi[2]
            wi[2] = _s32(v - 1)
            if v - 1 != 0 and v > 0:
                return
            if k == 1:
                self.add_trigger(1, wi[0])
            else:
                self.add_trigger(0xc, 0)
        elif k == 2:
            self.hooks.append(('FieldClass::SetTriggerKeyPush',))
        elif k == 0xd:
            self.hooks.append(('PaletteCtrlClass::IsPaletteChange', wi[2]))
            if not self.world.palette_busy:
                self.add_trigger(0xe, wi[2])
        elif k == 0x12:
            if not self.actor_action_active(wi[2]):
                self.add_trigger(0x15, wi[2])
        elif k == 0x16:
            self.hooks.append(('SoundCtrlClass::IsPlayBGM',))
            if not self.world.bgm_playing:
                self.add_trigger(0x23, 0)

    def actor_action_active(self, eid):
        for k in range(N_CHARAS):
            a = CHARAS + k * CHARA_SIZE
            if self.m.fc[a + CH_FLAGS + 1] >> 3 & 1 and self.r(a + CH_ACTION) == eid \
                    and self.r(a + CH_ACTION_STATE) == 4:
                return True
        return False

    def move_wait(self, wi) -> int:
        """MoveWait: 1 = still waiting, 0 = done (frame registry may be set)."""
        if wi[1] == 0:
            return 0
        self.update_wait(wi)
        if not self.triggers:
            return 1
        hit = False
        for t, p in self.triggers:
            k = wi[1]
            if not (0 <= k < len(WAIT_TRIGGER)) or t != WAIT_TRIGGER[k]:
                continue
            if not 1 <= k <= 0x12:
                hit = True
                continue
            if k == 1:
                hit = hit or p == wi[0]
            elif k == 2:
                v = _u32(wi[2])
                bits = _u32(p) & v & 0xff
                VM.set_variable(self.m, v >> 24, v >> 8 & 0xffff, bits)
                hit = hit or bits != 0
            elif k in (4, 5, 6):
                self.w(FRAME + 16, 1)
                self.w(FRAME + 20, self.r(SELECT_RESULTS + 8 * p))
                self.w(FRAME + 24, 0)
                hit = True
            elif k in (0xd, 0xf, 0x11, 0x12):
                hit = hit or p == wi[2]
            else:
                hit = True
        if hit:
            wi[1] = wi[2] = 0
            return 0
        return 1

    # ------------------------------------------------------------ one command ----
    def move_event_script(self, rec) -> int:
        e = self.events[rec[R_EVENT]]
        if len(e.scripts) <= rec[R_LINE]:
            return ST_END
        self.clear_frame(registry=3)
        self.w(FRAME, rec[R_EVENT])
        self.w(FRAME + 4, rec[R_ROOT])
        self.w(FRAME + 8, e.id)
        self.w(FRAME + 12, rec[R_LINE])
        op = e.scripts[rec[R_LINE]]
        self._spent += 1
        if self.budget is not None and self._spent > self.budget:
            raise Runaway(f'more than {self.budget} commands in one pass')
        fr = self.frame()
        self.run_op(self, op, fr)
        self.set_frame(fr)
        bit = OBSERVED_BY_OP.get(op[0] if op else -1)
        if bit and self.m.r32(OBSERVE) & bit:
            self.update_event_appear()
        f = self.frame()
        reg = f[4]
        if reg == 0:
            rec[R_LINE] = f[6]
        elif reg == 1:
            rec[R_LINE] = f[5]
        elif reg == 3:
            rec[R_LINE] = rec[R_LINE] + 1
        elif reg == 4:
            rec[R_LINE] = len(e.scripts)
        if f[14] == 1 and (f[16] == 1 or rec[R_PARALLEL] == 0):
            self.set_next_mode(f[15], rec[R_ROOT] if f[11] == 1 else 0)
        if f[7] == 1:
            self.push(rec[R_ROOT], rec[R_STATE], rec[R_PARALLEL], rec[R_EVENT], rec[R_LINE])
            self.push(rec[R_ROOT], ST_NEW, rec[R_PARALLEL], f[8], f[9])
            ret = ST_CALL
        elif f[11] == 1:
            wi = self.waits[rec[R_ROOT]]
            wi[1], wi[2] = f[12], f[13]
            ret = ST_WAIT_REQ
        else:
            ret = ST_RUN if rec[R_LINE] < len(e.scripts) else ST_END
        self.set_frame([-1, -1] + [0] * (FRAME_WORDS - 2))
        return ret

    # ------------------------------------------------------------ one event ----
    def move_event(self, i, sync: bool) -> bool:
        if not self.fc8(START_DISABLED) and self.check_start(i):
            self.start(i)
        n = self.counts[i] - 1
        if n < 0:
            return sync
        rec = self.pop(i)
        if not sync and rec[R_PARALLEL] == 0:
            return False                              # the popped record is dropped
        if self.is_update_next_scene_change():
            return sync
        while True:
            st = rec[R_STATE]
            if st == ST_NEW:
                rec[R_STATE] = ST_RUN
            elif st == ST_RUN:
                rec[R_STATE] = self.move_event_script(rec)
            elif st == ST_WAIT_REQ:
                rec[R_STATE] = ST_WAITING
                self.push(rec[R_ROOT], ST_WAITING, rec[R_PARALLEL], rec[R_EVENT], rec[R_LINE])
                return sync and rec[R_PARALLEL] != 0
            elif st == ST_WAITING:
                wi = self.waits[rec[R_ROOT]]
                self.clear_frame(registry=2)
                done = self.move_wait(wi) == 0
                if done and self.r(FRAME + 16) == 1:
                    rec[R_LINE] = self.r(FRAME + 20)
                if not done:
                    self.push(rec[R_ROOT], rec[R_STATE], rec[R_PARALLEL], rec[R_EVENT], rec[R_LINE])
                    return sync and rec[R_PARALLEL] != 0
                rec[R_STATE] = ST_RUN
            elif st == ST_CALL:
                rec[R_STATE] = ST_RUN
                rec = self.pop(i)
                if rec is None:
                    raise RuntimeError('call with an empty stack (the original reads NULL)')
            elif st == ST_END:
                if self.counts[rec[R_ROOT]] < 1:
                    return sync
                rec = self.pop(i)
                if rec is None:
                    raise RuntimeError('end with an empty stack (the original reads NULL)')
            if self.is_update_next_scene_change():
                return sync

    def move_events(self):
        """MoveEvent(): UpdateEventAppear, then every event in index order; the *sync*
        permission passes from one event to the next."""
        self._spent = 0
        self.update_event_appear()
        sync = True
        for i in range(self.n_total):
            if self.is_update_next_main_mode():
                return
            sync = self.move_event(i, sync)

    # ------------------------------------------------------------ frame producers ----
    def check_range_event(self):
        """CheckRangeEvent: for each map event with boot 6..8 on the player's layer whose
        rect holds the player and that appears: range_in_always; + range_in_trigger when a
        step just ended; + range_in_select when the select key was pressed."""
        layer, x, y = self.world.player
        for e in self.events[:self.n_map]:
            h = e.header
            if not 6 <= h[8] <= 8 or h[0x2e] != _u32(layer):
                continue
            if not self.check_appear(h):
                continue
            if h[2] <= x < h[2] + h[4] and h[3] <= y < h[3] + h[5]:
                self.add_trigger(0x1c, e.id)
                if self.world.player_move_end:
                    self.add_trigger(0x1b, e.id)
                if self.world.key_select:
                    self.add_trigger(0x1d, e.id)

    def move_timer(self):
        """MoveTimer: the script timer (op 0x06) — one tick per field frame."""
        fc = self.m.fc
        b = fc[TIMER_FLAGS]
        if not b >> 1 & 1:
            return
        if b & 1:
            t = max(self.r(TIMER) + (1 if b & 4 else -1), 0)
            t = min(t, self.world.timer_max)
            self.w(TIMER, t)
            if t != 0 and t != self.world.timer_max:
                if not b >> 3 & 1:
                    return
            else:
                b &= 0xfe
                fc[TIMER_FLAGS] = b
                if not b >> 3 & 1:
                    return
        elif not b >> 3 & 1:
            return
        sub = self.r(TIMER_SUB) + 1
        self.w(TIMER_SUB, sub)
        if sub == 15:
            fc[TIMER_FLAGS] = (b & 0xf7) | 1

    def main_frame(self, injected=()):
        """The event part of one MoveMainProcess frame: range triggers, MoveEvent, the
        trigger queue emptied, then (after the charas / message / fade producers, which a
        caller injects as triggers for the *next* frame) the countdown specials and
        MoveTimer."""
        for t, p in injected:
            self.add_trigger(t, p)
        self.check_range_event()
        self.move_events()
        self.clear_triggers()
        self.move_timer()
