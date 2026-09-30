"""The two chara-collision trigger producers behind boot conditions 2 and 3.

Reference model of ``FieldClass::MoveCharaActiveHit(int*)`` fx:103944 and
``FieldClass::MoveCharaPassiveHit(int*, int)`` fx:104036 (``docs/formats/events.md`` "Where
triggers come from").  Both ask ``CheckMovePass(chara, layer, x, y, dx, dy)`` (collision —
the caller's answer here) for the step in direction *d* (``s_MoveDirToMoves``: dx = word d,
dy = word 8 + d); only **2 = blocked by a chara** goes on.  The blocker is the **first** of
the 64 chara records (FieldClass+0xc68, 200 bytes each) with flag 0x800 (byte +0x49 bit 3)
standing on the target cell (layer +8, x +0xc, y +0x10 equal).

* **active_hit** (0x19, *blocker id*) — ``MoveCharaControl``: the controlled chara (the
  player) walks into it.  Not when the blocker's state word +0x78 is 1, 2, 4, 7 or 8, and
  only while the blocker has an action running (+0x44 < +0x68).
* **passive_hit** (0x1a, *mover id*) — a scripted command (``SetNextCharaCommand``) or an
  auto-wander step (``MoveCharaAuto``) of an event chara is blocked, and the blocker is the
  player chara (FieldClass+0x9a68) in state +0x78 = 1.

HIGH (ARM, ``tools/event_oracle.py`` family ``hits``).
"""

from __future__ import annotations

from . import scheduler as S

ACTIVE_HIT, PASSIVE_HIT = 0x19, 0x1a
PLAYER_PTR = 0x9a68
ACTIVE_EXCLUDED_STATES = 0x196          # bits 1, 2, 4, 7, 8


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _blocker(m, layer, x, y):
    for k in range(S.N_CHARAS):
        c = S.CHARAS + k * S.CHARA_SIZE
        if m.fc[c + 0x49] >> 3 & 1 and m.r32(c + 8) == layer & 0xFFFFFFFF \
                and m.r32(c + 0xc) == x & 0xFFFFFFFF and m.r32(c + 0x10) == y & 0xFFFFFFFF:
            return c
    return None


def _step(m, ch, d, dirs, check_move_pass, hooks):
    dx, dy = dirs[d], dirs[8 + d]
    layer, x, y = (_s32(m.r32(ch + o)) for o in (8, 0xc, 0x10))
    hooks.append(('FieldClass::CheckMovePass', layer, x, y, dx, dy))
    return layer, x + dx, y + dy, check_move_pass(layer, x, y, dx, dy)


def active_hit(sched, ch, dirs, check_move_pass, hooks):
    """MoveCharaActiveHit(chara at FieldClass offset ``ch``), direction = word +0x18."""
    m = sched.m
    layer, tx, ty, r = _step(m, ch, _s32(m.r32(ch + 0x18)), dirs, check_move_pass, hooks)
    if r != 2:
        return
    b = _blocker(m, layer, tx, ty)
    if b is None:
        return
    st = m.r32(b + 0x78)
    if st < 9 and ACTIVE_EXCLUDED_STATES >> st & 1:
        return
    if _s32(m.r32(b + 0x68)) <= _s32(m.r32(b + 0x44)):
        return
    sched.add_trigger(ACTIVE_HIT, m.r32(b))


def passive_hit(sched, ch, d, dirs, check_move_pass, hooks, player):
    """MoveCharaPassiveHit(chara at ``ch``, direction ``d``); ``player`` = the FieldClass
    offset FieldClass+0x9a68 points at (None if it points outside the chara table)."""
    m = sched.m
    layer, tx, ty, r = _step(m, ch, d, dirs, check_move_pass, hooks)
    b = _blocker(m, layer, tx, ty) if r == 2 else None
    if b is not None and b == player and m.r32(b + 0x78) == 1:
        sched.add_trigger(PASSIVE_HIT, m.r32(ch))
