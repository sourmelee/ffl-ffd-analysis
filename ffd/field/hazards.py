"""Field hazards — poison while walking and damage floors (``formats/field_constant.md`` §2.6).

Reference model of the original Android routines (``fx:N`` = line of the decompile):

* ``FieldClass::MovePlayer`` fx:101043 — when the player finished a step
  (``IsPlayerMoveEnd``): ``IsDamagedFloor`` → ``DamagedFloor`` (GameClass+0x169c8 = 1), then
  ``IsDiseaseDamageEnabled`` (common event slot 0x21 of ``field_constant.dat``: enabled iff it
  leaves bank-2 var 0 == 1) and ``IsDamagedPoison`` → ``DamagedPoison`` (GameClass+0x169c8 = 1).
* ``IsDamagedPoison`` fx:123300 — the **step counter** (bank-0 var ``fc[0x2f]``, retail 16;
  written by scripts, never by the engine) ≥ ``fc[0x85]`` and a multiple of it (``fc[0x85]`` = 0:
  the counter must be 0), and some party slot 0..7 holds a member with status & 0xc1 == 1
  (poisoned, not Stone, not KO).
* ``DamagedPoison`` fx:123274 — for each such member (slots 0..7): ``ReserveSE(0xc)``, damage
  ``max(1, max HP / fc[0x83])`` (division by 0 → 1), then ``SetMemberHp``'s rule.
* ``IsDamagedFloor`` fx:123236 — the player chara has flag 0x40, its floor attribute has effect
  0x10, and some slot 0..7 holds a member with status & 0x20c0 == 0 (not KO, Stone, bit13).
* ``DamagedFloor`` fx:123340 — for each such member: ``ReserveSE2(0xc)``, damage
  ``max(1, HP / fc[0x84])``, the same HP rule.
* The HP rule (``SetMemberHp`` fx:123377 inlined): not for Stone (bit6); HP = min(max(HP − d,
  1 if not KO else 0), max HP) — **a hazard never knocks a member out**; if the new HP > 0 and
  the member was KO, bit7 is cleared (a following bit6 test is dead: Stone returned early).

HIGH (ARM, ``tools/field_oracle.py`` families ``poison``, ``floor``, ``sethp``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

SE_HAZARD = 0xc
PARTY_SLOTS = 8


@dataclass
class Member:
    """The MEMBER_STATUS fields the hazards touch."""
    hp: int              # +0x118
    max_hp: int          # +0x1f0
    status: int          # +0x120 (bit0 poison, bit6 stone, bit7 KO, bit13 …)
    mp: int = 0          # +0x11c
    max_mp: int = 0      # +0x1f4


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def _cdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def _poisoned(m) -> bool:
    return m is not None and (m.status & 0xc1) == 1


def _grounded(m) -> bool:
    return m is not None and (m.status & 0x20c0) == 0


def hp_rule(m: Member, d: int) -> None:
    """The HP update both hazards share (``SetMemberHp(m, −d, relative)``)."""
    st = m.status & 0xFFFFFFFF
    if st >> 6 & 1:
        return
    hp = max(_s32(m.hp - d), (~st >> 7) & 1)
    hp = min(hp, m.max_hp)
    m.hp = hp
    if hp > 0 and st & 0x80:
        # the original then tests the old word's bit6 (→ status &= 0xffffdf42), which the
        # Stone guard above has already excluded: dead code
        m.status = st & 0xffffff7f


def is_damaged_poison(fc: bytes, words, party) -> bool:
    """FieldClass::IsDamagedPoison (``words`` = FieldClass words from +0xe7ac)."""
    steps = _s32(words[fc[0x2f]])
    k = fc[0x85]
    if k > steps:
        return False
    q = _cdiv(steps, k) if k else 0
    if steps != q * k:
        return False
    return any(_poisoned(m) for m in party[:PARTY_SLOTS])


def damaged_poison(fc: bytes, party, hooks=None) -> None:
    """FieldClass::DamagedPoison."""
    for m in party[:PARTY_SLOTS]:
        if _poisoned(m):
            if hooks is not None:
                hooks.append(('SoundCtrlClass::ReserveSE', SE_HAZARD))
            d = max(_cdiv(m.max_hp, fc[0x83]) if fc[0x83] else 0, 1)
            hp_rule(m, d)


def is_damaged_floor(player_flag40: bool, floor_effect10: bool, party) -> bool:
    """FieldClass::IsDamagedFloor (the chara flag and the floor attribute are inputs)."""
    return bool(player_flag40 and floor_effect10 and any(_grounded(m) for m in party[:PARTY_SLOTS]))


def damaged_floor(fc: bytes, party, hooks=None) -> None:
    """FieldClass::DamagedFloor."""
    for m in party[:PARTY_SLOTS]:
        if _grounded(m):
            if hooks is not None:
                hooks.append(('SoundCtrlClass::ReserveSE2', SE_HAZARD))
            d = max(_cdiv(m.hp, fc[0x84]) if fc[0x84] else 0, 1)
            hp_rule(m, d)


def set_member_hp(m: Member, value: int, absolute: bool) -> None:
    """FieldClass::SetMemberHp(member, value, absolute) — also the script HP ops' rule."""
    st = m.status & 0xFFFFFFFF
    if st >> 6 & 1:
        return
    v = value if absolute else _s32(m.hp + value)
    hp = min(max(v, (~st >> 7) & 1), m.max_hp)
    m.hp = hp
    if hp > 0 and st >> 7 & 1:
        m.status = st & 0xffffff7f


@dataclass
class StepResult:
    floor: bool = False
    poison: bool = False
    hooks: list = field(default_factory=list)


def step_hazards(fc: bytes, words, party, player_flag40: bool, floor_effect10: bool,
                 disease_enabled: bool) -> StepResult:
    """The hazard part of FieldClass::MovePlayer after a finished step (decompile order):
    the floor first, then poison (each sets GameClass+0x169c8 = 1 when it fires)."""
    r = StepResult()
    if is_damaged_floor(player_flag40, floor_effect10, party):
        damaged_floor(fc, party, r.hooks)
        r.floor = True
    if disease_enabled and is_damaged_poison(fc, words, party):
        damaged_poison(fc, party, r.hooks)
        r.poison = True
    return r
