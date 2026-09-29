"""Job / AP / ability progression — executable reference of the Android engine.

This module is FFOracle's *normative* model of FFD's progression chain, so
that FFSmith / FFSeraph can be implemented (and tested) against it::

    battle AP pool ─► AddAp ─► per-job AP / job level ─► 20-entry learn table
      ─► learned masks (ability <128, magic <256) + slot capacity
      ─► equip list ─► equipped slots ─► passive selection ─► battle commands
                                                   └──► command level masks ─► castable spells

Every function mirrors one original routine in ``libjniproxy.so`` (Android
arm64, SHA-256 4c6dec4c…93e).  Citations use ``fx:N`` = line in
``Decomp/Functions/libjniproxy_c.c``.  Where the machine code was executed under
Unicorn (``tools/job_oracle.py``) the docstring says **ARM-verified**; those
functions are pinned by ``tests/fixtures/job_oracle_vectors.json``.

Spec prose: ``docs/formats/job_progression.md``.  Field layouts of the three
boot tables (jobs §6, abilities §3, commands §4) live here too because the
chain cannot be expressed without them.

Conventions
-----------
* ``job levels`` are 0..20 (0 = nothing learned yet, 20 = MASTER).  Entry
  ``learn[k]`` is granted on the transition k → k+1.
* Member arrays (levels / caps / AP) and the learned-jobs bitmask cover job
  ids 0..19 only.  Jobs 20..32 are guest-only variants and never gain AP.
* Out-of-domain inputs the engine would mishandle (negative ids, levels > 20)
  raise :class:`ValueError` instead of emulating memory corruption.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------

JOB_LEVEL_MAX = 20          # hard-coded 0x14 everywhere (AddAp, IsMemberAddApEnable, menu)
LEARN_ENTRIES = 20
MEMBER_JOB_SLOTS = 20       # m+0xc4 levels, m+0xd8 caps, m+0xec AP, GameClass+0x21524 mask
MAX_SLOTS = 6               # six s16 cells at m+0x304
JOB_BODY_SIZE = 126
ABILITY_BODY_SIZE = 24
COMMAND_BODY_SIZE = 25
JOBLESS_JOB = 1             # "すっぴん" — +2 slots once its level is forced to 20

# learn-entry kinds (job +0x54+k)
LEARN_NONE = 0
LEARN_ABILITY = 1           # id = ability-table id (boot §3, 113 entries)
LEARN_MAGIC = 2             # id = magic-table id (boot §2, 512 entries)
LEARN_SPECIAL = 3           # id 1 = "One ability slot gained!" (sysmsg 0x151)
SPECIAL_SLOT = 1

# job +0x91 flag bits
JOB_FLAG_AP = 0x01          # has job levels / earns AP / appears in mastery checks
JOB_FLAG_LISTED = 0x02      # shown in item "who can equip" grid (MenuClass::DrawItemDetail)

# battle-menu commands always appended after the ability-derived ones
TAIL_COMMANDS = (2, 3, 4)   # Item, Defend, Change (SetMemberCommandAbility fx:140694)

# per-member modifier indices (m+0x138 + 4*k) relevant to rewards
MOD_GIL_PCT, MOD_EXP_PCT, MOD_AP_PCT, MOD_DROP_PCT, MOD_RARE_PCT = 10, 11, 12, 13, 14


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def _cdiv(a: int, b: int) -> int:
    """C integer division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


# --------------------------------------------------------------------------
# boot tables
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class LearnEntry:
    threshold: int      # s16 AP cost of this level (NOT cumulative)
    kind: int           # LEARN_*
    ident: int          # s16 ability / magic / special id


@dataclass(frozen=True)
class JobRecord:
    """One boot §6 job record (``GameClass::LoadJobData`` fx:133867 → 0x98-byte struct)."""

    id: int
    name: str
    side_mask: int               # b0  → +0x10  1 = Light, 2 = Dark, 3 = both (vs member +0x32)
    gfx: Tuple[int, int, int, int]  # b1..b4 → +0x11/+0x14/+0x12/+0x15 (model/palette ids)
    equip_type_mask: int         # b5..8 BE32 → +0x18: seeds member +0x128 (bit t-1 = item type t)
    growth: Tuple[int, ...]      # b9..15 → +0x1d..+0x23: HP, MP, STR, SPD, VIT, INT, MND %
    equip_class: int             # b16 → +0x1c: bit (b16+1) of an item's job mask (+0x5c)
    base_slots: int              # b17 → +0x24
    innate: Tuple[int, ...]      # b18..23 → +0x25..+0x2a: built-in ability ids (0 = none)
    learn: Tuple[LearnEntry, ...]  # b24..123: 20 × (s16 thr, u8 kind, s16 id)
    menu_order: int              # b124 → +0x90: ascending sort key of the job menu
    flags: int                   # b125 → +0x91

    @property
    def ap_enabled(self) -> bool:
        return bool(self.flags & JOB_FLAG_AP)

    @property
    def listed(self) -> bool:
        return bool(self.flags & JOB_FLAG_LISTED)

    def threshold_at(self, level: int) -> int:
        """The s16 the engine reads at ``+0x2c + 2*level``.

        For level 20 that address is the first two *kind* bytes (the struct is
        little-endian in memory), which is what AddAp's entry gate really
        compares against 0 for a mastered job.  ARM-verified.
        """
        if 0 <= level < LEARN_ENTRIES:
            return self.learn[level].threshold
        if level == LEARN_ENTRIES:
            return _s16(self.learn[0].kind | (self.learn[1].kind << 8))
        raise ValueError(f"job level {level} outside 0..20")

    def cumulative_ap(self) -> List[int]:
        """Total AP needed to reach level k+1 from level 0 (display helper)."""
        out, t = [], 0
        for e in self.learn:
            t += e.threshold
            out.append(t)
        return out

    def slot_levels(self) -> List[int]:
        """Job levels (1-based) at which a type-3/id-1 entry grants a slot."""
        return [k + 1 for k, e in enumerate(self.learn)
                if e.kind == LEARN_SPECIAL and e.ident == SPECIAL_SLOT]


def decode_job_record(body: bytes, job_id: int = 0, name: str = "") -> JobRecord:
    if len(body) < JOB_BODY_SIZE:
        raise ValueError(f"job body {len(body)} < {JOB_BODY_SIZE}")
    learn = tuple(LearnEntry(*struct.unpack_from(">hBh", body, 24 + 5 * k))
                  for k in range(LEARN_ENTRIES))
    return JobRecord(
        id=job_id, name=name, side_mask=body[0], gfx=(body[1], body[2], body[3], body[4]),
        equip_type_mask=struct.unpack_from(">I", body, 5)[0],
        growth=tuple(body[9:16]), equip_class=body[16], base_slots=body[17],
        innate=tuple(body[18:24]), learn=learn, menu_order=body[124], flags=body[125])


def parse_job_records(boot: bytes) -> List[JobRecord]:
    from .parser import parse_jobs_android
    return [decode_job_record(r["body"], r["id"], r.get("name", ""))
            for r in parse_jobs_android(boot) if len(r.get("body", b"")) >= JOB_BODY_SIZE]


@dataclass(frozen=True)
class AbilityDef:
    """Boot §3 'ability' record (the table the code calls *passive*; it also
    holds every command-granting ability).  ``LoadPassiveAbility`` fx:134215,
    24-byte body → 0x30-byte struct."""

    id: int
    name: str
    cost: int            # b0  +0x10  slot cells used when equipped
    stat_mask: int       # b1  +0x11  (FFSeraph PASSIVES.md)
    stat_flat: int       # b2  +0x12
    stat_pct: int        # b3  +0x13
    category: int        # b4  +0x14  upgrade family (e.g. 6 = White Magic LvN)
    priority: int        # b5  +0x15  rank inside the family (Lv number)
    command: int         # b6  +0x16  command-table id granted (0 = pure passive)
    rank: int            # b7..8 s16 +0x18  command level bits (Lv3 = 0b111)
    equip_types: int     # b9..12 u32 +0x1c  OR'd into member +0x128 (equippable item types)
    flags124: int        # b13..14 s16 +0x20 OR'd (sign-extended) into member +0x124
    flags12c: int        # b15..16 s16 +0x22 OR'd into member +0x12c (bit2 dual wield, bit3 Recollect)
    flags130: int        # b17 +0x24 OR'd into member +0x130; bit0 magic-derived candidate,
                         #     bit2 innate-upgrade / excluded from rank union, bit2|bit3 hidden
    mod1: Tuple[int, int]  # (b18 +0x25 type, b19 +0x27 value) → member modifier block +0x138
    mod2: Tuple[int, int]  # (b20 +0x26 type, b21 +0x28 value)
    sort_group: int      # b22 +0x29 (SortMemberSelectAbilityList)
    sort_flags: int      # b23 +0x2a

    @property
    def selectable(self) -> bool:
        return (self.flags130 & 0x0C) == 0


def decode_ability_record(body: bytes, ability_id: int = 0, name: str = "") -> AbilityDef:
    if len(body) < ABILITY_BODY_SIZE:
        raise ValueError(f"ability body {len(body)} < {ABILITY_BODY_SIZE}")
    b = body
    return AbilityDef(
        id=ability_id, name=name, cost=b[0], stat_mask=b[1], stat_flat=b[2], stat_pct=b[3],
        category=b[4], priority=b[5], command=b[6], rank=struct.unpack_from(">h", b, 7)[0],
        equip_types=struct.unpack_from(">I", b, 9)[0],
        flags124=struct.unpack_from(">h", b, 13)[0], flags12c=struct.unpack_from(">h", b, 15)[0],
        flags130=b[17], mod1=(b[18], b[19]), mod2=(b[20], b[21]), sort_group=b[22],
        sort_flags=b[23])


def parse_ability_defs(boot: bytes) -> List[AbilityDef]:
    from ..abilities.parser import parse_passive_abilities_android
    return [decode_ability_record(r["body"], r["id"], r.get("name", ""))
            for r in parse_passive_abilities_android(boot)]


@dataclass(frozen=True)
class CommandDef:
    """Boot §4 battle-command record (``LoadCommandAbility`` fx:134114, 25 B → 0x30)."""

    id: int
    name: str
    w10: int             # b0..1  +0x10
    b12: int             # b2     +0x12
    w14: int             # b3..4  +0x14
    b16: int             # b5     +0x16
    status_block: int    # b6..7  +0x18  command unusable while BTLACT+0xb4 & mask (IsAbilityUse)
    weapon_types: int    # b8..9  +0x1a  if nonzero, needs a hand item whose type bit is set
    target_class: int    # b10    +0x1c  (BSC_SetAction)
    w1e: int             # b11..12 +0x1e
    category_mask: int   # b13..16 +0x20  magic categories listed / level words routed
    flags24: int         # b17..18 +0x24  (bit11: blocked at 3 Focus charges)
    default_action: int  # b19    +0x26
    action_script: int   # b20..21 +0x28  bank-1 bsc.dat script + 1 (0 = none)
    side_mask: int       # b22    +0x2a  field-menu filter vs member +0x32 (0 = any)
    menu_sort: int       # b23    +0x2b
    menu_flags: int      # b24    +0x2c  bit0 listed, bit1 via ability, bit2 via learned magic


def decode_command_record(body: bytes, command_id: int = 0, name: str = "") -> CommandDef:
    if len(body) < COMMAND_BODY_SIZE:
        raise ValueError(f"command body {len(body)} < {COMMAND_BODY_SIZE}")
    b = body
    u16 = lambda o: struct.unpack_from(">H", b, o)[0]
    return CommandDef(
        id=command_id, name=name, w10=u16(0), b12=b[2], w14=u16(3), b16=b[5],
        status_block=u16(6), weapon_types=u16(8), target_class=b[10], w1e=u16(11),
        category_mask=struct.unpack_from(">I", b, 13)[0], flags24=u16(17),
        default_action=b[19], action_script=u16(20), side_mask=b[22], menu_sort=b[23],
        menu_flags=b[24])


def parse_command_defs(boot: bytes) -> List[CommandDef]:
    from ..abilities.parser import parse_command_abilities_android
    return [decode_command_record(r["body"], r["id"], r.get("name", ""))
            for r in parse_command_abilities_android(boot)]


# --------------------------------------------------------------------------
# member state
# --------------------------------------------------------------------------

@dataclass
class MemberProgress:
    """The progression slice of a 0x4c4-byte MEMBER_STATUS."""

    job: int = 1                                    # +0x34
    job_levels: List[int] = field(default_factory=lambda: [0] * MEMBER_JOB_SLOTS)  # +0xc4 (s8)
    job_caps: List[int] = field(default_factory=lambda: [0] * MEMBER_JOB_SLOTS)    # +0xd8 (s8)
    job_ap: List[int] = field(default_factory=lambda: [0] * MEMBER_JOB_SLOTS)      # +0xec (s16)
    jp: int = 0                                     # +0xc0 (0..255)
    abilities: set = field(default_factory=set)     # +0x9c  bitmask, ids < 128
    magic: set = field(default_factory=set)         # +0x5c  bitmask, ids < 256
    side_mask: int = 0                              # +0x32
    job_system: bool = True                         # +0xbc bit0

    def level(self, job: Optional[int] = None) -> int:
        return self.job_levels[self.job if job is None else job]


def member_progress_from_bytes(b) -> MemberProgress:
    """The :class:`MemberProgress` slice of a MEMBER_STATUS byte image."""
    def s8(v):
        return v - 256 if v & 0x80 else v
    return MemberProgress(
        job=b[0x34], job_levels=[s8(b[0xc4 + k]) for k in range(MEMBER_JOB_SLOTS)],
        job_caps=[s8(b[0xd8 + k]) for k in range(MEMBER_JOB_SLOTS)],
        job_ap=[struct.unpack_from('<h', b, 0xec + 2 * k)[0] for k in range(MEMBER_JOB_SLOTS)],
        jp=struct.unpack_from('<I', b, 0xc0)[0], side_mask=b[0x32],
        magic={i for i in range(256) if b[0x5c + (i >> 3)] >> (i & 7) & 1},
        abilities={i for i in range(128) if b[0x9c + (i >> 3)] >> (i & 7) & 1},
        job_system=bool(b[0xbc] & 1))


def write_member_progress(b: bytearray, m: MemberProgress) -> None:
    """Store ``m`` back into a MEMBER_STATUS byte image (inverse of the above)."""
    b[0x34] = m.job & 0xff
    b[0x32] = m.side_mask & 0xff
    for k in range(MEMBER_JOB_SLOTS):
        b[0xc4 + k] = m.job_levels[k] & 0xff
        b[0xd8 + k] = m.job_caps[k] & 0xff
        struct.pack_into('<h', b, 0xec + 2 * k, _s16(m.job_ap[k]))
    struct.pack_into('<I', b, 0xc0, m.jp & 0xFFFFFFFF)
    b[0x5c:0x7c] = bytes(sum(1 << (i & 7) for i in m.magic if i >> 3 == k) for k in range(32))
    b[0x9c:0xac] = bytes(sum(1 << (i & 7) for i in m.abilities if i >> 3 == k) for k in range(16))
    b[0xbc] = (b[0xbc] & ~1) | int(m.job_system)


def new_game_caps(initial_cap: int = 3) -> List[int]:
    """``InitGameData`` fx:135069 fills all 20 caps with the scenario byte
    (boot §1 record tail[5+10] → GameClass+0x1a0c8; 3 in every retail bank)."""
    return [initial_cap] * MEMBER_JOB_SLOTS


# --------------------------------------------------------------------------
# AP → job level → learning
# --------------------------------------------------------------------------

def is_member_add_ap_enable(job: JobRecord, m: MemberProgress) -> bool:
    """``GameClass::IsMemberAddApEnable`` fx:140907.  ARM-verified."""
    if not job.ap_enabled:
        return False
    lv = m.job_levels[m.job]
    return lv < JOB_LEVEL_MAX and lv < m.job_caps[m.job] and job.threshold_at(lv) > 0


@dataclass
class AddApResult:
    levelled: bool                       # AddAp's return value
    learned: List[Tuple[int, int]]       # (kind, id) in grant order (GameClass+0x1806c/+0x1766c)
    levels_gained: int
    trace: List[str]                     # engine side-calls, for oracle comparison


MagicQuery = Callable[[MemberProgress, int], bool]


def add_ap(jobs: Sequence[JobRecord], m: MemberProgress, ap: int, *,
           shared_abilities: Iterable[int] = (),
           is_magic_learned: Optional[MagicQuery] = None) -> AddApResult:
    """``GameClass::AddAp(slot, ap)`` fx:140927.  ARM-verified.

    Mutates ``m``.  ``is_magic_learned`` stands in for ``IsMagicLearn`` (shared
    + member bits + linked spells, see FFSeraph MAGIC_KNOWLEDGE.md); default is
    "member bit set".  ``trace`` records the side calls in order:
    ``'init_slots'`` (InitMemberAbilitySlot(m,false)) and ``'job_status'``
    (SetJobStatus(m,false)).
    """
    shared = set(shared_abilities)
    knows_magic = is_magic_learned or (lambda mm, i: i in mm.magic)
    J = jobs[m.job]
    j = m.job
    lv = m.job_levels[j]
    res = AddApResult(False, [], 0, [])
    if not (J.ap_enabled and J.threshold_at(lv) > 0):
        return res                                    # gate: nothing touched
    m.job_ap[j] = _s16(m.job_ap[j] + ap)
    ret = False
    if lv < JOB_LEVEL_MAX:
        ret = lv < m.job_caps[j]
        if lv < m.job_caps[j]:
            progressed = False
            while True:
                e = J.learn[lv]
                if m.job_ap[j] < e.threshold:
                    res.levelled = progressed         # stop: remaining AP is kept
                    return res
                _grant(e, m, shared, knows_magic, res)
                lv += 1
                m.job_levels[j] = lv
                m.job_ap[j] = _s16(m.job_ap[j] - e.threshold)
                res.levels_gained += 1
                res.trace.append("job_status")
                if lv > JOB_LEVEL_MAX - 1:
                    ret = True                        # mastered
                    break
                progressed = True
                if not lv < m.job_caps[j]:
                    break                             # reached the cap
    m.job_ap[j] = 0                                   # cap / master: leftover AP discarded
    res.levelled = ret
    return res


def _grant(e: LearnEntry, m: MemberProgress, shared: set, knows_magic: MagicQuery,
           res: AddApResult) -> None:
    if e.kind == LEARN_SPECIAL:
        res.learned.append((LEARN_SPECIAL, e.ident))
    elif e.kind == LEARN_MAGIC:
        if e.ident < 0:
            raise ValueError(f"negative magic id {e.ident}")
        if not knows_magic(m, e.ident):
            res.learned.append((LEARN_MAGIC, e.ident))
            if e.ident < 0x100:
                m.magic.add(e.ident)
    elif e.kind == LEARN_ABILITY:
        if e.ident < 0:
            raise ValueError(f"negative ability id {e.ident}")
        if e.ident < 0x80 and (e.ident in shared or e.ident in m.abilities):
            return                                    # already known: silent, no message
        res.learned.append((LEARN_ABILITY, e.ident))
        if e.ident < 0x80:
            m.abilities.add(e.ident)
            res.trace += ["init_slots", "job_status"]


def slot_capacity(job: JobRecord, m: MemberProgress) -> int:
    """Equip-slot count m+0x302, recomputed by ``SetJobStatus`` fx:135866.  ARM-verified."""
    jl = m.job_levels[m.job] if job.ap_enabled else 0
    if jl > LEARN_ENTRIES:
        raise ValueError(f"job level {jl} > 20")
    cap = job.base_slots
    if m.job == JOBLESS_JOB and m.job_levels[JOBLESS_JOB] > JOB_LEVEL_MAX - 1:
        cap += 2
    for k in range(max(0, jl)):
        e = job.learn[k]
        if e.kind == LEARN_SPECIAL and e.ident == SPECIAL_SLOT and cap < MAX_SLOTS:
            cap += 1
    return cap


def job_status_values(base_hp: int, base_mp: int, base_stat: int, growth: Sequence[int],
                      job_level: int, bonus_hp: int = 0, bonus_mp: int = 0,
                      bonus_stats: Sequence[int] = (0, 0, 0, 0, 0)):
    """Numeric core of ``SetJobStatus`` fx:135918-135990.  ARM-verified.

    ``base_*`` are the §8 level-row fields (HP/MP signed BE16, stat u8);
    ``growth`` the job's 7 percents; ``job_level`` the *current* job's level
    (0 when the job is not AP-enabled); ``bonus_hp`` = m.s16[+0x3c]+m.s16[+0x40],
    ``bonus_mp`` = m.s16[+0x3e]+m.s16[+0x42], ``bonus_stats`` = m.s16[+0x44..+0x4c].

    Returns ``(final, unmastered)`` 7-tuples (HP, MP, STR, SPD, VIT, INT, MND):
    ``final`` → m+0x1d4.. (includes the job-level bonus: +job_level % of the
    job-scaled base), ``unmastered`` → m+0x1b8.. (same without it).
    """
    jl = job_level

    def scaled(base_fp: int, pct: int) -> int:
        return max(1, _cdiv(_s32(base_fp * pct), 100))

    base = [scaled(base_hp * 256, growth[0]), scaled(base_mp * 256, growth[1])]
    base += [scaled(base_stat * 256, p) for p in growth[2:7]]
    bonus = [bonus_hp * 256, bonus_mp * 256] + [b * 256 for b in bonus_stats]
    caps = [9999, 999, 255, 255, 255, 255, 255]
    final, plain = [], []
    for b, bo, cap in zip(base, bonus, caps):
        f = _s32(bo + b + _cdiv(_s32(b * jl), 100))
        p = _s32(b + bo)
        final.append(max(1, min(f >> 8, cap)))
        plain.append(max(1, min(p >> 8, cap)))
    return tuple(final), tuple(plain)


# --------------------------------------------------------------------------
# job menu / caps / mastery
# --------------------------------------------------------------------------

def job_menu(jobs: Sequence[JobRecord], learned_jobs: int, side_mask: int) -> List[int]:
    """``MenuClass::CreateJobList`` fx:154675: learned (mask bit, ids 1..19),
    side-compatible jobs, ordered by ``menu_order`` with the engine's exchange sort."""
    lst = [j.id for j in jobs[1:]
           if j.id < MEMBER_JOB_SLOTS and (learned_jobs >> j.id) & 1 and j.side_mask & side_mask]
    n = len(lst)
    for i in range(n - 1):
        for k in range(i, n):
            if jobs[lst[k]].menu_order < jobs[lst[i]].menu_order:
                lst[i], lst[k] = lst[k], lst[i]
    return lst


def can_raise_job_cap(job: JobRecord, m: MemberProgress, job_id: int) -> bool:
    """``MenuClass::JobFunc`` fx:157350: spend 1 JP to raise one job's level cap."""
    return m.jp > 0 and job.ap_enabled and m.job_caps[job_id] < JOB_LEVEL_MAX


def raise_job_cap(job: JobRecord, m: MemberProgress, job_id: int) -> bool:
    if not can_raise_job_cap(job, m, job_id):
        return False
    m.job_caps[job_id] += 1                # fx:157474
    m.jp -= 1
    return True


def add_jp(m: MemberProgress, amount: int) -> None:
    """``GameClass::AddJp`` fx:141111 (event opcode 0x73): clamp 0..255, only
    for members with the job system (+0xbc bit0)."""
    if m.job_system:
        m.jp = max(0, min(0xFF, m.jp + amount))


def is_job_all_master(jobs: Sequence[JobRecord], m: MemberProgress) -> bool:
    """``GameClass::IsJobAllMaster`` fx:138427: every AP job sharing a side bit
    with the member is at 20.  (Checked over *all* such jobs, learned or not.)"""
    if not m.job_system:
        return False
    for j in jobs:
        if j.ap_enabled and (j.side_mask & m.side_mask) and m.job_levels[j.id] < JOB_LEVEL_MAX:
            return False
    return True


def learn_level_for(job: JobRecord, defs: Sequence[AbilityDef], ability_id: int,
                    category: int) -> int:
    """``GetPassiveAbilityLearnJobLvFromDivision`` fx:139495 → entry index or -1.  ARM-verified."""
    for k, e in enumerate(job.learn):
        if e.kind != LEARN_ABILITY:
            continue
        c = defs[e.ident].category
        if (c == 0 and e.ident == ability_id) or (c != 0 and c == category):
            return k
    return -1


# --------------------------------------------------------------------------
# learned abilities → equipment of slots → passives → commands
# --------------------------------------------------------------------------

def innate_abilities(job: JobRecord, defs: Sequence[AbilityDef], learned: Iterable[int]) -> List[int]:
    """``InitMemberAbilitySlot`` fx:138521: the job's built-in list (m+0x2f6),
    with learned upgrades (flags130 bit2, same category, higher priority).  ARM-verified."""
    known = set(learned)
    lst = [a for a in job.innate if a]
    for u in range(len(defs)):
        if u < 0x80 and u in known and defs[u].flags130 & 0x04 and lst:
            for i, a in enumerate(lst):
                if defs[a].category == defs[u].category and defs[a].priority < defs[u].priority:
                    lst[i] = u
    return lst


def selectable_abilities(defs: Sequence[AbilityDef], learned: Iterable[int],
                         commands_only: bool = False) -> List[int]:
    """``CreateMemberSelectAbilityList`` fx:139277 — the equip menu (and the
    Memorandom pool when ``commands_only``).  ARM-verified."""
    known = set(learned)
    out: List[int] = []
    for u in range(3, min(len(defs), 0x80)):
        d = defs[u]
        if u not in known or not d.selectable:
            continue
        if d.category:
            hit = next((i for i, v in enumerate(out) if v == u or (
                d.category == defs[v].category and defs[v].priority < d.priority)), None)
            if hit is not None:
                out[hit] = u
                continue
        if not commands_only or d.command:
            out.append(u)
    return out


@dataclass
class PassiveState:
    selected: List[int] = field(default_factory=list)          # m+0x310/+0x312
    command_levels: List[int] = field(default_factory=lambda: [0] * 20)  # m+0x28c (u16)


def add_passive(st: PassiveState, u: int, defs: Sequence[AbilityDef],
                cmds: Sequence[CommandDef], learned: Iterable[int]) -> None:
    """Selection + command-level part of ``AddPassiveAbility`` fx:140516.
    (Flag/modifier effects: FFSeraph PASSIVES.md.)  ARM-verified."""
    if u < 1:
        return
    d = defs[u]
    sel = st.selected
    if d.command == 0:
        if len(sel) > 0x7F:
            return
        sel.append(u)
    elif not sel:
        sel.append(u)
    else:
        replaced = same_cmd = False
        for i, v in enumerate(sel):
            if v == u:
                return
            if defs[v].command == d.command:
                if defs[v].rank < d.rank:
                    sel[i] = u
                same_cmd = True
                break
            if d.category == defs[v].category and defs[v].priority < d.priority:
                replaced = True
                sel[i] = u
        if not same_cmd and not replaced:
            if len(sel) > 0x7F:
                return
            sel.append(u)
    if d.command:
        mask = cmds[d.command].category_mask
        known = set(learned)

        def route(rank: int) -> None:
            for k in range(20):
                if mask >> k & 1:
                    st.command_levels[k] = (st.command_levels[k] | rank) & 0xFFFF

        route(d.rank)
        for y in range(3, min(len(defs), 0x80)):
            dy = defs[y]
            if (y in known and y != u and not dy.flags130 & 0x04 and
                    dy.command == d.command and dy.cost == d.cost):
                route(dy.rank)


def collect_passives(job: JobRecord, defs: Sequence[AbilityDef], cmds: Sequence[CommandDef],
                     learned: Iterable[int], slots: Sequence[int], capacity: int,
                     item_abilities: Sequence[int] = (), known_magic_categories: Iterable[int] = (),
                     innate: Optional[Sequence[int]] = None) -> PassiveState:
    """``SetMemberPassiveAbility`` fx:140395 candidate order: Attack(1), innate
    list, equipped cells [0, capacity), item abilities, magic-derived
    (flags130 bit0).  ``known_magic_categories`` = categories of spells the
    member knows (IsMagicLearn).  ARM-verified (with IsMagicLearn stubbed)."""
    known = set(learned)
    st = PassiveState()
    inn = innate_abilities(job, defs, known) if innate is None else list(innate)
    add_passive(st, 1, defs, cmds, known)
    for a in inn:
        add_passive(st, a, defs, cmds, known)
    for c in list(slots)[:capacity]:
        add_passive(st, c, defs, cmds, known)
    for a in item_abilities:
        add_passive(st, a, defs, cmds, known)
    cats = set(known_magic_categories)
    for u, d in enumerate(defs):
        if d.flags130 & 1 and d.command and any(
                cmds[d.command].category_mask >> (c & 0x1F) & 1 for c in cats):
            add_passive(st, u, defs, cmds, known)
    return st


def battle_commands(st: PassiveState, defs: Sequence[AbilityDef]) -> List[int]:
    """``SetMemberCommandAbility`` fx:140694 (also inlined in
    SetMemberEquipStatus): m+0x412/+0x414.  ARM-verified."""
    return [defs[v].command for v in st.selected if defs[v].command] + list(TAIL_COMMANDS)


def castable_spells(magic_cats_levels: Sequence[Tuple[int, int]], known: Iterable[int],
                    command_levels: Sequence[int]) -> List[int]:
    """``SetMemberMgcLearnParam`` fx:139223 → m+0x2b4 usable-spell bitmask.

    ``magic_cats_levels[s] = (category=body[0], level=body[1])``.  A known
    spell is castable when its level is 0 or bit (level-1) of its category's
    command-level word is set.  ARM-verified.
    """
    known = set(known)
    out = []
    for s, (cat, lvl) in enumerate(magic_cats_levels):
        if s in known and (lvl == 0 or (_s16(command_levels[cat]) >> ((lvl - 1) & 0x1F)) & 1):
            out.append(s)
    return out


# --------------------------------------------------------------------------
# EXP and character level (AddExp / LevelUp / GetLevel)
# --------------------------------------------------------------------------

LEVEL_ROWS_SCANNED = 0x62   # rows 1..98 of the boot level table (*(GC+0x213f8)); 99 levels


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def level_of_exp(thresholds: Sequence[int], exp: int) -> int:
    """``GameClass::GetLevel`` fx:140810 / the scan inside ``LevelUp`` and ``SetJobStatus``:
    the number of rows k = 1..98 (in order) whose EXP threshold is <= ``exp`` before the
    first one that is not (0-based level; the row index into the level table).
    ``thresholds[k]`` = row k's BE s32 at +7 of its 9-byte record.  ARM-verified."""
    lv = 0
    while lv < LEVEL_ROWS_SCANNED:
        if exp < _s32(thresholds[lv + 1]):
            break
        lv += 1
    return lv


def add_exp(thresholds: Sequence[int], exp: int, gained: int) -> int:
    """``GameClass::AddExp`` fx:140874 — the member's new EXP (+0x38): ``exp + gained``
    (32-bit wrap), at least 0, at most row 98's threshold (the level-99 cap).
    ARM-verified."""
    return min(max(_s32(exp + gained), 0), _s32(thresholds[LEVEL_ROWS_SCANNED]))


def party_member_index(party: Sequence[int], side: int, slot: int) -> int:
    """``GameClass+0x21428 + side·0x20 + slot·4`` — the member index of a party slot (−1 =
    empty).  ``party`` is the flat word array starting at +0x21428 (two sides of 8 and
    whatever follows: AddExp accepts slot 8, which reads the next side's slot 0)."""
    return _s32(party[side * 8 + slot])


def level_up(thresholds: Sequence[int], party: Sequence[int], side: int, slot: int,
             exp_of: Callable[[int], int], level_byte_of: Callable[[int], int]) -> bool:
    """``GameClass::LevelUp(slot)`` fx:140835: True (and ``SetJobStatus(member, false)``,
    which recomputes the level) when the EXP-table level exceeds the member's signed level
    byte +0x114.  Slots ≥ 8 and empty slots → False; member indices ≥ 0x18 count as level 0
    (so a negative level byte still "levels up").  It always clears the learned-entry count
    GameClass+0x17654 first.  One call reports one level-up however many levels were gained.
    ARM-verified."""
    if not 0 <= slot < 8:
        return False
    idx = party_member_index(party, side, slot)
    if idx == -1:
        return False
    lv = level_of_exp(thresholds, exp_of(idx)) if 0 <= idx < 0x18 else 0
    b = level_byte_of(idx) & 0xFF
    return (b - 256 if b & 0x80 else b) < lv


# --------------------------------------------------------------------------
# battle reward → AddAp
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class RewardMember:
    alive: bool                 # actor present and not (BTLACT+0xb4 & 0xc0)
    ap_enabled: bool            # IsMemberAddApEnable at battle end
    exp_pct: int = 0            # member modifier +0x164
    gil_pct: int = 0            # +0x160
    ap_pct: int = 0             # +0x168


def battle_rewards(exp_pool: int, gil_pool: int, ap_pool: int,
                   party: Sequence[RewardMember]) -> dict:
    """``BattleClass::BattleScaduleWin`` fx:71760-71965 — summary form.  The ARM-verified
    reference is ``ffd.battle.victory.battle_scadule_win`` (bonus sums count standing
    *party-side* members; the EXP divisor counts every standing party slot).

    Bonus percents are summed over living members.  EXP is split between the
    living (``max(1, exp // alive)``); gil is added once; AP is **not** split:
    it gets the bonus only if at least one living member can take AP, and then
    the whole pool is fed to ``AddAp`` for *each* living member that passes
    IsMemberAddApEnable (otherwise the pool is zeroed).
    """
    alive = [p for p in party if p.alive]
    exp_b = sum(p.exp_pct for p in alive)
    gil_b = sum(p.gil_pct for p in alive)
    ap_b = sum(p.ap_pct for p in alive)
    gil = _cdiv(gil_b * gil_pool, 100) + gil_pool if gil_pool > 0 else 0
    exp_each = 0
    if exp_pool > 0 and alive:
        total = _cdiv(exp_b * exp_pool, 100) + exp_pool
        exp_each = max(1, _cdiv(total, len(alive)))
    ap = 0
    if ap_pool > 0 and any(p.ap_enabled for p in alive):
        ap = _cdiv(ap_b * ap_pool, 100) + ap_pool
    return {"gil": gil, "exp_each": exp_each, "ap": ap,
            "ap_receivers": [i for i, p in enumerate(party) if p.alive and p.ap_enabled and ap > 0]}
