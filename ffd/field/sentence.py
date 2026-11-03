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

**The setup and the rest (0.37.0)** — ``script_sentence`` (``ScriptSentence``, op 0x01: the
script's bytes into the first free slot, the message wrapped at the slot's width into its
strings), ``init_sentence_info`` / ``init_sentence``, ``release_sentence`` (one slot / all) and
``is_sentence_active``; the slot's other words: +0x20 the mode (0 fade, 1 scroll, 2 line by
line — its fade frames divided by the lines), +0x24 the alignment, +0x28 the spacing, +0x2c /
+0x30 x, y, +0x34 / +0x38 w, h, +0x3c / +0x40 colours A / B (RGB). HIGH (ARM,
``tools/text_oracle.py`` family ``script``; the drawing is ``ffd.text.field_text.draw_sentence``).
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
                        if j < len(arr) and arr[j] is not None:    # (past the table: heap bytes)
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


# ================================================================== the setup (0.37.0) ===
def get_buff_to_word(buf: bytes, off: int) -> int:
    """``GetBuffToWord``: two bytes, big-endian, **signed** (0x8000 is −32768)."""
    v = buf[off] << 8 | buf[off + 1]
    return v - 0x10000 if v & 0x8000 else v


def _cdiv(a: int, b: int) -> int:
    a, b = _s32(a), _s32(b)
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


def init_sentence_info(m) -> None:
    """``InitSentenceInfo`` (and the clear ``MoveSentence`` / ``ReleaseSentence()`` end with):
    byte FC+0x5b8 = 0, every slot cleared, its index restored."""
    m.fc[ACTIVE] = 0
    for off in range(SLOTS, SLOTS + N_SLOTS * SLOT_SIZE, 4):
        m.w32(off, 0)
    for k in range(N_SLOTS):
        m.w32(SLOTS + k * SLOT_SIZE, k)


def init_sentence(m, strings) -> None:
    """``InitSentence``: the 16 string-table pointers FC+0xa40.. cleared (not freed)."""
    for k in range(N_SLOTS):
        strings[k] = None


def _free_slot(m, strings, k, hooks) -> None:
    b = SLOTS + k * SLOT_SIZE
    idx = _s32(m.r32(b))
    arr = strings.get(idx)
    if arr is None:
        return
    for j in range(_s32(m.r32(b + 0x10))):
        if j < len(arr) and arr[j] is not None:
            hooks.append(('_FREE', idx, j))
            arr[j] = None
    hooks.append(('_FREE', idx))
    strings[idx] = None


def release_sentence(m, strings, k, hooks) -> None:
    """``ReleaseSentence(slot)``: the slot's strings and their table freed (by its index)."""
    _free_slot(m, strings, k, hooks)


def release_sentences(m, strings, hooks) -> None:
    """``ReleaseSentence()``: every slot's strings freed, then ``InitSentenceInfo``."""
    for k in range(N_SLOTS):
        _free_slot(m, strings, k, hooks)
    init_sentence_info(m)


def is_sentence_active(m) -> bool:
    """``IsSentenceActive`` — as compiled it ANDs the 16 states: true only when every slot is
    in use (op 0x01's callers test a single slot instead)."""
    return all(m.r32(SLOTS + k * SLOT_SIZE + 4) != 0 for k in range(N_SLOTS))


def script_sentence(m, buf: bytes, font, small: bool, message, strings, calls) -> int:
    """``ScriptSentence(buf)``: byte FC+0x5b8 = 1; the first slot whose state is 0 takes
    the frames in ``buf[3..4]``, the frames shown ``[5..6]``, the mode, alignment and spacing
    ``[7..9]``, x, y, w, h ``[10..17]``, the flag byte ``[0x12]`` and colours A / B
    ``[0x13..0x18]``; the message ``GetMessageData(buf[1..2])`` is wrapped at w
    (``CalcStrLineCount`` / ``CreateStrParseMessage`` in the App's font — at size 14 when
    *small*: language types 1 / 2 on map 0x57d of story bank 0xe, then back to 16); the frames
    out are the frames in (divided by the lines in mode 2); state and next state 1, or 2
    without frames in.  Returns the slot's offset in the FieldClass, 0 when every slot is busy.
    *strings* (index → strings) receives the slot's lines under its number."""
    from ffd.text import layout as L
    ident = get_buff_to_word(buf, 1)
    m.fc[ACTIVE] = 1
    k = next((j for j in range(N_SLOTS) if m.r32(SLOTS + j * SLOT_SIZE + 4) == 0), None)
    if k is None:
        return 0
    b = SLOTS + k * SLOT_SIZE
    if small and font is not None:
        font.set_size(14)
    for off, v in ((0x14, get_buff_to_word(buf, 3)), (0x18, get_buff_to_word(buf, 5)), (0x20, buf[7]),
                   (0x24, buf[8]), (0x28, buf[9]), (0x2c, get_buff_to_word(buf, 10)),
                   (0x30, get_buff_to_word(buf, 12)), (0x34, get_buff_to_word(buf, 14)),
                   (0x38, get_buff_to_word(buf, 16)), (0x3c, buf[0x13] << 16 | buf[0x14] << 8 | buf[0x15]),
                   (0x40, buf[0x16] << 16 | buf[0x17] << 8 | buf[0x18])):
        m.w32(b + off, v)
    calls.append(['GetMessageData', ident])
    msg = message(ident)
    width = _s32(m.r32(b + 0x34))
    n = L.calc_str_line_count(font, msg, width)
    fin = _s32(m.r32(b + 0x14))
    m.w32(b + 0x10, n)
    fout = fin
    if _s32(m.r32(b + 0x20)) == 2:
        fout = _cdiv(fin, n) if n != 0 else 0
    state = 1 if fin >= 1 else 2
    m.w32(b + 0x1c, fout)
    m.w32(b + 0xc, 0)
    m.w32(b + 8, state)
    m.w32(b + 0x44, int(buf[0x12] != 0) | int(m.r32(b + 0x18) == 0) << 1 | int(fout > 0) << 2)
    m.w32(b + 4, state)
    strings[k] = list(L.create_str_parse_message(font, msg, width))[:max(n, 0)]
    if small and font is not None:
        font.set_size(16)
    return b
