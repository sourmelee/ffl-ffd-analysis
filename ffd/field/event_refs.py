"""The event VM's chara, event and map references (GetReference targets 4, 6, 0x11).

Reference model of ``FieldClass::GetReferenceChara`` fx:121632, ``GetReferenceEvent``
fx:122063 and ``GetReferenceMap`` fx:122677 (``docs/formats/events.md`` "Chara, event and map
references").  Arguments are the reference's (p2, k = type, i = index).

* **Target 4 "chara"** is a *party member* record (GameClass+0x1a180 + 0x4c4·p2, p2 < 24),
  not a field actor;
* **target 6 "event"** reads a loaded event (p2 = its id) or, for the player's id
  (``field_constant.dat`` byte 0x0b, retail 125), the player chara; type 0 exposes the
  scheduler (current / caller / root line and id of the event's record stack, its state);
* **target 0x11 "map"** reads the loaded map header fields.

Invalid types / indices return 0 with one debug print.  The movement tables
``s_MoveDirToMoves`` (dx per direction 0..7, then dy) and the collision query
``GetPassFlags`` (event type 4) are inputs: the table is read from the binary by whoever
needs it, the collision belongs to the actor side.

HIGH (ARM, ``tools/event_oracle.py`` family ``evref``).
"""

from __future__ import annotations

import struct

from . import scheduler as S

MEMBER_BASE, MEMBER_SIZE, N_MEMBERS = 0x1a180, 0x4c4, 24
PARTY_SIDE, PARTY_TABLE = 0x21424, 0x21428
BAG_IN_USE, ABILITY_BAGS = 0x21730, 0x214f4
IMAGE_INFO = 0x9a78                       # FieldClass: 12 bytes per chara image
MAP_W, MAP_H, N_LAYERS = 0xdc18, 0xdc1c, 0xdc38
CH_X, CH_Y, CH_LAYER, CH_DIR, CH_IMAGE = 0xc, 0x10, 0x8, 0x60, 0x4
CH_STEP, CH_STEPS, CH_MOVE_ID = 0x44, 0x68, 0x50


def _u32(v):
    return v & 0xFFFFFFFF


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


class GameMem:
    """GameClass bytes (little-endian) for the member / party / learning lookups."""

    def __init__(self, size=0x22000):
        self.b = bytearray(size)

    def s8(self, o):
        return struct.unpack_from('<b', self.b, o)[0]

    def u8(self, o):
        return self.b[o]

    def s16(self, o):
        return struct.unpack_from('<h', self.b, o)[0]

    def u32(self, o):
        return struct.unpack_from('<I', self.b, o)[0]

    def s32(self, o):
        return struct.unpack_from('<i', self.b, o)[0]


# ------------------------------------------------------------------ target 4 ----
#: type 2 index → member word offset (index 0 is the level byte + 1)
STAT_WORDS = {1: 0x1f0, 2: 0x1f4, 3: 0x118, 4: 0x11c, 5: 0x20c, 6: 0x210, 7: 0x214, 8: 0x218,
              9: 0x21c, 10: 0x220, 11: 0x1f8, 12: 0x200, 13: 0x208, 14: 0x204, 15: 0x1fc,
              16: 0x120}


def get_member_no(g: GameMem, member: int) -> int:
    """GameClass::GetMemberNo: the member's slot 0..7 in the active party side, else −1."""
    side = g.s32(PARTY_SIDE)
    for k in range(8):
        if g.s32(PARTY_TABLE + side * 0x20 + 4 * k) == member:
            return k
    return -1


def is_ability_learn(g: GameMem, member: int, a: int) -> bool:
    if a > 0x7f:
        return False
    q = _cdiv(a, 8) if a < 0 else a >> 3
    bit = 1 << (a & 7)
    if g.u8(q + g.s32(BAG_IN_USE) * 0x10 + ABILITY_BAGS) & bit:
        return True
    return bool(g.u8(q + member * MEMBER_SIZE + MEMBER_BASE + 0x9c) & bit)


def get_reference_chara(g: GameMem, p2: int, k: int, i: int, prints: list) -> int:
    """GetReferenceChara(member p2, type k, index i) → u32."""
    base = MEMBER_BASE + p2 * MEMBER_SIZE
    ok = 0 <= p2 < N_MEMBERS

    def bad_member():
        prints.append(1)
        return 0
    if k == 0 and i in (0, 1):
        if not ok:
            return bad_member()
        return _u32(g.s8(base + 0x30)) if i == 0 else 0
    if k == 1 and i in (0, 1, 2):
        if not ok:
            return bad_member()
        job = g.u8(base + 0x34)
        return (_u32(g.s8(base + 0xc4 + job)), job, _u32(g.s16(base + 0xec + 2 * job)))[i]
    if k == 2 and (i == 0 or i in STAT_WORDS):
        if not ok:
            return bad_member()
        return _u32(g.s8(base + 0x114) + 1) if i == 0 else g.u32(base + STAT_WORDS[i])
    if k == 3:
        if not ok:
            return bad_member()
        return _u32(g.s16(base + 0x304 + 2 * i))
    if k == 4 and 0 <= i <= 4:
        if not ok:
            return bad_member()
        return _u32(g.s16(base + 0x4e + 2 * i))
    if k == 5:
        return int(is_ability_learn(g, p2, i))
    if k == 6 and i in (0, 1):
        if not ok:
            return bad_member()
        return g.u32(base + 0x134) if i == 1 else _u32(get_member_no(g, p2))
    if k == 7 and 0 <= i <= 4:
        if not ok:
            return bad_member()
        return g.u32(base + 0x58) >> i & 1
    prints.append(1)
    return 0


# ------------------------------------------------------------------ target 0x11 ----
MAP_FIELDS = {0: 0xad0, 1: 0xac0, 2: 0xad8, 3: 0xae0, 4: 0xdc58, 5: 0xae8, 7: 0xadc, 8: 0xae4,
              9: 0xad4, 10: 0xdc5c, 11: 0xaec}


def get_reference_map(m, k: int, i: int, areas: list, prints: list) -> int:
    """GetReferenceMap(p2, type k, index i): the loaded map's header fields.  Type 0: 0 the
    encounter ratio, 1 the area count, 2 / 3 battle backgrounds, 4 the current BGM, 5 the
    battle BGM, 6 the sum of the areas' rate words (area word 1), 7 / 8 more header words,
    9 / 10 / 11 the header copies of 0 / 4 / 5 (what ``LoadMap`` restores); type 1: 1 byte
    FC+0xdc30, 0 byte FC+0xdc31."""
    if k == 1 and i in (0, 1):
        return m.fc[0xdc31 if i == 0 else 0xdc30]
    if k == 0 and i == 6:
        n = _s32(m.r32(0xac0))
        return _u32(sum(areas[6 * a + 1] for a in range(max(n, 0))))
    if k == 0 and i in MAP_FIELDS:
        return m.r32(MAP_FIELDS[i])
    prints.append(1)
    return 0


# ------------------------------------------------------------------ target 6 ----
def to_move_cell(m, layers, layer, v, d, axis):
    """ToMoveCellX / Y: v + d, wrapped by the map width / height on layers whose wrap flag
    (layer record byte 3 for x, 4 for y) is set."""
    if 0 <= layer < _s32(m.r32(N_LAYERS)) and layers[layer][axis]:
        n = _s32(m.r32(MAP_W if axis == 0 else MAP_H))
        s = d + v + n
        q = _cdiv(s, n) if n else 0
        return s - q * n
    return d + v


def _info_slot(sched, idx, back_cur, back_other):
    """GetCurrent / Prev / Root EventInfo: the record of *idx*'s stack at (count − back),
    or — when *idx* is the event whose command is running — of the running root's stack."""
    m = sched.m
    if _s32(m.r32(S.FRAME)) == idx:
        root = _s32(m.r32(S.FRAME + 4))
        k = sched.counts[root] - back_cur
    else:
        root = idx
        k = sched.counts[idx] - back_other
    return sched.slots[root][max(k, 0)]


def event_active_state(sched, eid, player_id, player):
    """GetEventActiveState: 0 not appearing, 1 idle, 2 moving (step counter below its
    target), 3 a move just ended (its trigger is queued), 4 a record runs the event."""
    m = sched.m
    if eid == player_id:
        if _s32(m.r32(player + CH_STEP)) < _s32(m.r32(player + CH_STEPS)):
            return 2
        return 3 if (0x13, 0) in sched.triggers else 1
    idx = sched.event_index(eid)
    e = sched.events[idx]
    if not sched.check_appear(e.header):
        return 0
    if sched.event_active(eid):
        return 4
    if e.type == 0:
        a = sched.chara_of(eid)
        if a is None:
            raise RuntimeError('chara scan runs past the table')
        if _s32(m.r32(a + CH_STEP)) < _s32(m.r32(a + CH_STEPS)):
            return 2
        if (0x14, _s32(m.r32(a + CH_MOVE_ID))) in sched.triggers:
            return 3
    return 1


def get_reference_event(sched, eid: int, k: int, i: int, *, player_id: int, dirs, layers,
                        pass_flags=None, prints: list) -> int:
    """GetReferenceEvent(event id p2, type k, index i) → u32.  ``dirs`` = the 16 words of
    ``s_MoveDirToMoves`` (dx[8] then dy[8]); ``layers`` = [(wrap x, wrap y)] per map layer;
    ``pass_flags(chara, dir, x, y)`` = GetPassFlags(chara, dir, x, y, 0xf)."""
    m = sched.m
    player = eid == player_id
    idx = sched.event_index(eid)
    if not player and idx < 0:
        raise RuntimeError('unknown event id: the original reads the table at index -1')
    h = None if player else sched.events[idx].header

    def bad():
        prints.append(1)
        return 0
    if k == 0:
        if not 0 <= i <= 0xb:
            return bad()
        if i == 0:
            return _u32(eid)
        if i == 4:
            return event_active_state(sched, eid, player_id, sched.chara_of(player_id))
        if player:
            if i == 0xb:
                return 1
            if i == 9:
                return m.r32(sched.chara_of(eid) + S.CH_FLAGS)
            return bad()
        if i in (1, 2):
            return h[3 + i]
        if i in (3, 5, 6, 7, 8):
            back = {3: (0, 1), 5: (1, 2), 6: (1, 2), 7: (10, 11), 8: (10, 11)}[i]
            rec = _info_slot(sched, idx, *back)
            if i in (5, 7):
                return _u32(sched.event_id(rec[S.R_EVENT]))
            return _u32(rec[S.R_LINE])
        if i == 9:
            if h[7]:
                return (h[6] & 3) << 6
            return m.r32(sched.chara_of(eid) + S.CH_FLAGS)
        if i == 10:
            return h[8]
        return h[0x2f]
    if k == 1:
        if player or h[7] == 0:
            a = sched.chara_of(eid)
            x, y, layer, d = (_s32(m.r32(a + o)) for o in (CH_X, CH_Y, CH_LAYER, CH_DIR))
        else:
            x, y, layer, d = h[2], h[3], h[0x2e], 0
        if not 0 <= i < 0x17:
            return bad()
        pack = lambda px, py: _u32(px | layer << 20 | py << 8)  # noqa: E731
        if i == 0:
            return pack(x, y)
        if i <= 4:
            return _u32((x, y, layer, d)[i - 1])
        if i <= 8:
            s = ((i - 5) & 0xfe) - 1
            return pack(to_move_cell(m, layers, layer, x, s * (i & 1), 0),
                        to_move_cell(m, layers, layer, y, s * ((i - 5) & 1), 1))
        if i <= 0xc:
            return pack(to_move_cell(m, layers, layer, x, dirs[i - 9], 0),
                        to_move_cell(m, layers, layer, y, dirs[8 + i - 9], 1))
        if i <= 0x10:
            return _u32(to_move_cell(m, layers, layer, x, dirs[i - 0xd], 0))
        if i <= 0x14:
            return _u32(to_move_cell(m, layers, layer, y, dirs[8 + i - 0x11], 1))
        if i == 0x15:
            return int(layer == 0)
        return _u32(d ^ 1)
    if k == 2:
        return 0 if player else h[7]
    if k == 3:
        a = sched.chara_of(eid)
        if a is None or not 0 <= i <= 3:
            return bad()
        img = IMAGE_INFO + 12 * _s32(m.r32(a + CH_IMAGE))
        return m.r32((a + 0xac, img, img + 4, a + 0x1c)[i])
    if k == 4:
        a = sched.chara_of(eid)
        if a is None:
            return bad()
        x, y = _s32(m.r32(a + CH_X)), _s32(m.r32(a + CH_Y))
        u = _u32(i - 3)
        if u < 8:
            d = u >> 2
            x += dirs[u & 3]
            y += dirs[8 + (u & 3)]
        else:
            d = _u32(i - 1)
            if d > 1:
                d = _s32(m.r32(a + CH_LAYER))
        v = _s32(pass_flags(eid, _s32(d), x, y))
        adj = v + 15 if v < 0 else v
        return _u32(v & ~(adj >> 4) & 0xf)
    return bad()
