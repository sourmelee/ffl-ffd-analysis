"""Sentences: the timed caption slots behind op 0x01 and their ``sentence_end``.

Reference model of ``FieldClass::MoveSentence`` fx:115511 (``docs/formats/events.md``
"Sentences").  Byte FC+0x5b8 = sentences active; 16 slots of 0x48 bytes from FC+0x5bc:
+0 the slot's index, +4 state, +8 next state, +0xc frames in the state, +0x10 string count,
+0x14 fade-in frames, +0x18 shown frames, +0x1c fade-out frames, +0x44 flags (bit 1 wait for
a key, bit 2 fade out afterwards); FC+0xa40 + 8·index = the slot's strings.

Each frame, every slot with a state: a new state takes effect (entering 0 frees its strings)
and resets the frame count; the count steps; state 1 (fading in) goes to 2 after the fade-in
frames; state 2 (shown) — with flag 2 on the confirm keys / a press, else after the shown
frames — goes to 3 when flag 4 is set, else to 0; state 3 (fading out) goes to 0 after the
fade-out frames.  When every slot's state is 0 the sentence system is reset (all slots
cleared, indices restored, byte FC+0x5b8 = 0) and ``sentence_end`` (0xa) is queued.

HIGH (ARM, ``tools/event_oracle.py`` family ``sentence``).
"""

from __future__ import annotations

ACTIVE, SLOTS, SLOT_SIZE, N_SLOTS, STRINGS = 0x5b8, 0x5bc, 0x48, 16, 0xa40
SENTENCE_END = 0xa


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def move_sentence(m, strings, key, add_trigger, hooks):
    """``strings`` = {index: list of string ids or None} (the pointer table FC+0xa40, whose
    freeing is recorded in ``hooks``); ``key`` = confirm key or press this frame."""
    if not m.fc[ACTIVE]:
        return
    idle = True
    for k in range(N_SLOTS):
        b = SLOTS + k * SLOT_SIZE
        st = m.r32(b + 4)
        if st == 0:
            continue
        nxt = m.r32(b + 8)
        if st == nxt:
            cnt = _s32(m.r32(b + 0xc))
        else:
            if nxt == 0:
                idx = _s32(m.r32(b))
                arr = strings.get(idx)
                if arr is not None:
                    for j in range(_s32(m.r32(b + 0x10))):
                        if arr[j] is not None:
                            hooks.append(('_FREE', idx, j))
                            arr[j] = None
                    hooks.append(('_FREE', idx))
                    strings[idx] = None
            st = m.r32(b + 8)
            m.w32(b + 4, st)
            cnt = 0
        cnt = _s32(cnt + 1)
        m.w32(b + 0xc, cnt)
        idle = False
        f = m.r32(b + 0x44)
        if st == 3:
            if cnt == _s32(m.r32(b + 0x1c)):
                m.w32(b + 8, 0)
        elif st == 2:
            if not f >> 1 & 1:
                if cnt == _s32(m.r32(b + 0x18)):
                    m.w32(b + 8, 3 if f >> 2 & 1 else 0)
            elif key:
                m.w32(b + 8, 3 if m.fc[b + 0x44] >> 2 & 1 else 0)
        elif st == 1 and cnt == _s32(m.r32(b + 0x14)):
            m.w32(b + 8, 2)
    if idle:
        m.fc[ACTIVE] = 0
        for off in range(SLOTS, SLOTS + N_SLOTS * SLOT_SIZE, 4):
            m.w32(off, 0)
        for k in range(N_SLOTS):
            m.w32(SLOTS + k * SLOT_SIZE, k)
        add_trigger(SENTENCE_END, 0)
