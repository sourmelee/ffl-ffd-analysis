"""FFL Mobile battle resolution — reference model of the jar's ``BattleClass``.

Line-level transcriptions of static methods of ``c`` (decompile ``class_16``)
working on ``b`` actors (decompile ``class_17``, the Java original of
Android's ``BTLACT``: the C++ struct keeps the Java field order up to +0x150,
then inserts the fixed-damage pair, so Mobile ``field_744``.. sit 8 bytes
lower). Verified against the jar under the JVM oracle
(``tools/mobile_oracle.py battle``). Integer semantics are Java ``int``
(32-bit wrap, division truncating toward zero).

Actors are dicts keyed by decompile field names (``field_683`` …);
:data:`ACTOR_NAMES` maps them to meanings and to the Android BTLACT offset /
FFOracle catalogue name where one exists (``ffd.battle.actor.BTLACT_CATALOG``).

====================  ===========================  ====================================
model                 jar (this build)             Android counterpart (FFOracle)
====================  ===========================  ====================================
:func:`stat`          ``c.d(Lb;II)I``              ``_boosted`` + side modifiers
:func:`element_point` ``c.a(Lb;I)I``               ``physical.calc_element_point``
:func:`race_point`    ``c.b(Lb;I)I``               ``physical.calc_race_point``
:func:`mod_up`        ``c.b(Lb;II)I``              member ``phys_rev`` / ``mag_rev``
:func:`mod_down`      ``c.a(Lb;II)I``              —
:func:`revision`      ``c.a(Lb;IZ)I``              ``physical.calc_revision_dmg``
:func:`phys_damage`   ``c.a(Lb;Lb;I)I``            ``physical.calc_physic_attack_dmg``
:func:`add_hp`        ``c.d(Lb;I)V`` + ``c.z``     ``physical.add_damage_hp``
:func:`add_mp`        ``c.e(Lb;I)V``               ``physical.add_damage_mp``
:func:`equip_flag`    ``c.b(Lb;I)Z``               ``physical.check_equip_flag``
====================  ===========================  ====================================

Deltas against the ARM-verified Android models are listed per function
(``Mobile vs Android``) and collected in ``docs/formats/mobile_runtime.md``.
"""

from __future__ import annotations

from typing import Optional

from .rng import JavaRandom, rand as _jrand


def s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def jdiv(a: int, b: int) -> int:
    """Java ``a / b`` on ints (truncates toward zero; ArithmeticException on 0)."""
    if b == 0:
        raise ZeroDivisionError("/ by zero (original throws ArithmeticException)")
    q = abs(a) // abs(b)
    return s32(q if (a >= 0) == (b >= 0) else -q)


def mul(*xs: int) -> int:
    v = 1
    for x in xs:
        v = s32(v * x)
    return v


def asr(v: int, n: int) -> int:
    return s32(v) >> n


#: class_17 (``b``) — decompile field -> (meaning, Android BTLACT offset or None)
ACTOR_NAMES = {
    "field_683": ("present", 0x000), "field_684": ("slot (0-4 party, 5-12 enemies)", 0x004),
    "field_685": ("member (MEMBER_STATUS ``m``)", 0x008), "field_686": ("member id / monster id", 0x010),
    "field_687": ("side (0 party, 1 enemy)", 0x014), "field_688": ("script id", 0x018),
    "field_692": ("level", 0x028), "field_693": ("max HP", 0x02c), "field_694": ("HP", 0x030),
    "field_695": ("max MP", 0x034), "field_696": ("MP", 0x038), "field_697": ("STR", 0x03c),
    "field_698": ("VIT", 0x040), "field_699": ("INT", 0x044), "field_700": ("MND", 0x048),
    "field_701": ("weapon attack", 0x04c), "field_702": ("enemy power", 0x050), "field_703": ("hit %", 0x054),
    "field_704": ("DEF", 0x058), "field_705": ("EVA", 0x05c), "field_706": ("MDEF", 0x060),
    "field_707": ("MEVA", 0x064), "field_708": ("SPD", 0x068),
    "field_709": ("elements x5: attack, weak, half, null, absorb", 0x06c),
    "field_710": ("race x3: killer, membership (bit7 undead), resist", 0x080),
    "field_711": ("on-hit status", 0x08c), "field_712": ("on-hit chance", 0x090),
    "field_713": ("status immunity", 0x094), "field_714": ("timed immunity", 0x098),
    "field_715": ("auto timed statuses", 0x09c), "field_716": ("row (1 back)", 0x0a0),
    "field_717": ("boss class", 0x0a4), "field_718": ("damage rate %", 0x0a8),
    "field_719": ("element override", 0x0ac), "field_720": ("race override", 0x0b0),
    "field_721": ("status word", 0x0b4), "field_722": ("state word", 0x0b8), "field_723": ("result word", 0x0bc),
    "field_724": ("act word", 0x0c0), "field_725": ("statuses inflicted", 0x0c4),
    "field_726": ("pending HP delta", 0x0c8), "field_727": ("committed HP delta", 0x0cc),
    "field_728": ("pending MP delta", 0x0d0), "field_729": ("committed MP delta", 0x0d4),
    "field_730": ("pending status removal", 0x0d8), "field_731": ("committed removal", 0x0dc),
    "field_732": ("pending status add", 0x0e0), "field_733": ("committed add", 0x0e4),
    "field_734": ("pending timed mask", 0x0e8), "field_735": ("timed durations x18", 0x0ec),
    "field_736": ("barrier magic id", 0x134), "field_737": ("speed factor", 0x138),
    "field_738": ("next-turn delay %", 0x13c), "field_739": ("attack factor /32", 0x140),
    "field_740": ("physical taken factor /32", 0x144), "field_741": ("physical taken %", 0x148),
    "field_742": ("magic taken factor /32", 0x14c), "field_743": ("magic taken %", 0x150),
    "field_744": ("both hands hold weapons", 0x15c), "field_745": ("hand mode", 0x160),
    "field_746": ("hand item ids x2", 0x164), "field_747": ("hand item types x2", 0x16c),
    "field_748": ("hand in use (-1 both)", 0x174), "field_749": ("hand index", 0x178),
    "field_750": ("weapon id in use", 0x17c),
    "field_761": ("timers / boosts x44 (Android +0x1b0.. +0x25c)", 0x1b0),
    "field_809": ("leave 1 HP", 0x631),
}


class MBattle:
    """The ``c`` statics and tables the resolution routines read."""

    def __init__(self, items, rng: Optional[JavaRandom] = None, members=None, magic=None):
        self.items = items                    # tables.parse_table(.., "items") (decompile names)
        self.magic = magic or []              # j.a:[Ln; (class_20.field_1015) magic/ability records
        self.selected = []                    # c.d:[Lb; first c.ap entries (class_16.field_637/636)
        self.cover = [None] * 13              # c.e:[Lb; (class_16.field_639) cover substitutes
        self.targets = []                     # c.c:[Lb; first c.ao entries (class_16.field_635/634)
        self.members = members or []          # j.a:[Lm; (class_20.field_993) as member dicts
        self.side = [0] * 17                  # c.n:[I  (class_16.field_539): side modifiers [side*6+k],
                                              #   [12]/[13] regen timers, [14] field element, [15] %, [16] turns
        self.side2 = [0] * 17                 # c.n:[I  second modifier table (records with flag 0x800)
        self.flags = 0                        # c.S:I   (class_16.field_609): bit16 break damage limit,
                                              #   bit1 field element pending, bit9 keep last-attacker
        self.actors = []                      # c.a:[Lb; (class_16.field_540) the 13 battle slots
        self.field_magic = 0                  # c.N:I   (class_16.field_597) pending field-element ability
        self.speed = 45                       # c.Q:I   (class_16.field_605) battle-speed constant
                                              #   (30 38 45 50 56 62)[config j.m]
        self.rng = rng or JavaRandom(0)

    def rand(self, n: int) -> int:
        return _jrand(self.rng, n)

    def item(self, iid: int):
        """``j.a(I)Lk;`` — None outside 0..639 (callers then dereference: NullPointerException)."""
        if 0 <= iid < 640 and iid < len(self.items):
            return self.items[iid]
        return None

    def spell(self, mid: int):
        """``j.a(I)Ln;`` (class_20.method_939) — unchecked array access."""
        if not 0 <= mid < len(self.magic):
            raise IndexError(f"magic {mid} (ArrayIndexOutOfBoundsException)")
        return self.magic[mid]


#: element factor table ``c.a:[I`` (class_16.field_520): k = 1 weak, 2 half, 3 null, 4 absorb
ELEMENT_FACTORS = (16, 24, 8, 0, -16)


def stat(bt: MBattle, a: dict, k: int, which: int) -> int:
    """``c.d(Lb;II)I``: an attribute with its boosts and (k >= 0) side modifier k.

    which: 0 level, 1 STR, 2 weapon attack, 3 INT, 4 MND, 5 speed factor, 6 SPD, 7 VIT.
    Boost sources: state bit26 (``field_761[36..40]``), act bit2 (``[22]``),
    act bit3 (INT ``[24]``), act bit4 (MND ``[26]``); several add up minus 100 each.
    Mobile vs Android: same combination rule as Android's ``_boosted``.
    """
    v = boost = n = 0
    st, act, t = a["field_722"], a["field_724"], a["field_761"]
    if which == 0:
        v = a["field_692"]
    elif which == 1:
        v = a["field_697"]
        if st & 0x4000000: boost = t[36]; n += 1
        if act & 4: boost = s32(boost + t[22]); n += 1
    elif which == 2:
        v = a["field_701"]
    elif which == 3:
        v = a["field_699"]
        if act & 8: boost = t[24]; n += 1
        if st & 0x4000000: boost = s32(boost + t[38]); n += 1
        if act & 4: boost = s32(boost + t[22]); n += 1
    elif which == 4:
        v = a["field_700"]
        if act & 16: boost = t[26]; n += 1
        if st & 0x4000000: boost = s32(boost + t[39]); n += 1
        if act & 4: boost = s32(boost + t[22]); n += 1
    elif which == 5:
        v = a["field_737"]
    elif which == 6:
        v = a["field_708"]
        if st & 0x4000000: boost = t[40]; n += 1
        if act & 4: boost = s32(boost + t[22]); n += 1
    elif which == 7:
        v = a["field_698"]
        if st & 0x4000000: boost = t[37]; n += 1
        if act & 4: boost = s32(boost + t[22]); n += 1
    if boost > 0:
        if n > 1:
            boost = s32(boost - (n - 1) * 100)
        v = jdiv(mul(v, boost), 100)
    if k >= 0:
        return max(0, s32(v + jdiv(mul(v, bt.side[k + a["field_687"] * 6]), 100)))
    return max(0, v)


def element_point(bt: MBattle, t: dict, elem: int) -> int:
    """``c.a(Lb;I)I``: 16 neutral; x24/16 weak, x8/16 half, 0 null, negated absorb.

    The battlefield element (side[14..16]) sets the base; a forced element mode
    (state bit22, ``field_761[28]`` = mode 1..4 for the mask ``field_761[29]``)
    replaces the natural one and sets result bit12.
    Mobile vs Android: Android applies the forced mode only to physical hits
    (``phys`` argument); Mobile has no such argument and applies it to every
    element check (magic included).
    """
    e = 16
    if bt.side[16] > 0 and (elem & bt.side[14]):
        e = jdiv(16 * bt.side[15], 100)
    for k in range(1, 5):
        if t["field_722"] & 0x400000 and t["field_761"][28] == k and (t["field_761"][29] & elem):
            t["field_723"] = s32(t["field_723"] | 0x1000)
            e = jdiv(mul(e, ELEMENT_FACTORS[k]), 16)
        elif t["field_709"][k] & elem:
            e = jdiv(mul(e, ELEMENT_FACTORS[k]), 16)
    return e


def race_point(t: dict, race: int) -> int:
    """``c.b(Lb;I)I``: 16, +8 when the target is of the race, halved by its resist (= Android)."""
    r = 16
    if race & t["field_710"][1]:
        r += 8
    if race & t["field_710"][2]:
        r >>= 1
    return r


def mod_up(a: dict, v: int, k: int) -> int:
    """``c.b(Lb;II)I``: party member modifier ``m.field_209[k]`` as +% (0..200 % of v)."""
    if a["field_683"] and a["field_687"] == 0:
        m = a["field_685"]
        return max(0, jdiv(mul(v, min(200, max(0, 100 + m["field_209"][k]))), 100))
    return v


def mod_down(a: dict, v: int, k: int) -> int:
    """``c.a(Lb;II)I``: modifier as a reduction (0..100 % of v)."""
    if a["field_683"] and a["field_687"] == 0:
        m = a["field_685"]
        return max(0, jdiv(mul(v, min(100, max(0, 100 - m["field_209"][k]))), 100))
    return v


def revision(bt: MBattle, a: dict, v: int, phys: bool) -> int:
    """``c.a(Lb;IZ)I`` (CalcRevisionDmg). Same rule as Android: Berserk x1.5, Curse /2,
    Mini/Toad 0 (physical) / Silence /2, Curse /2, Toad 0 (magic); member modifier
    19 (physical) / 20 (magic); charge (state bit19) % and act bit31; damage rate %."""
    st = a["field_721"]
    r = v
    if phys:
        if st & 512:
            r = s32(v + (v >> 1))
        if st & 16384:
            r >>= 1
        if st & 48:
            r = 0
        r = mod_up(a, r, 19)
    else:
        if st & 8:
            r = v >> 1
        if st & 16384:
            r >>= 1
        if st & 32:
            r = 0
        r = mod_up(a, r, 20)
    if a["field_722"] & 0x80000:
        r = jdiv(mul(r, a["field_761"][20]), 100)
        a["field_724"] = s32(a["field_724"] | 0x80000000)
    return jdiv(mul(r, a["field_718"]), 100)


def equip_flag(bt: MBattle, a: dict, mask: int) -> bool:
    """``c.b(Lb;I)Z``: any of the 5 items of the party member has flags (body 19-20) & mask."""
    if a["field_683"] and a["field_687"] == 0:
        m = bt.members[a["field_686"]]           # the global member array, not field_685
        for s in range(5):
            iid = m["field_181"][s]
            if iid > 0:
                it = bt.item(iid)
                if it is not None and it["field_269"] & mask:
                    return True
    return False


def _hp_pct(a: dict) -> int:
    return jdiv(mul(a["field_694"], 100), a["field_693"])


def phys_damage(bt: MBattle, a: dict, t: dict, pct: int) -> int:
    """``c.a(Lb;Lb;I)I`` (CalcPhysicAttackDmg). Negative = absorbed.

    Mobile vs Android: no fixed-damage path (Android BTLACT +0x154/+0x158);
    otherwise the same formula, including the HP-proportional weapon bonuses
    (member modifiers 26 / 27) and the back-row rule. Random draw: Rand(spread)
    unless act bit25.
    """
    if a["field_809"]:
        return s32(t["field_694"] - 1)
    if a["field_687"] == 0:
        lv = stat(bt, a, 0, 0)
        st = stat(bt, a, 3, 1)
        w = a["field_701"]
        m = a["field_685"]
        if m["field_209"][26] > 0:
            p = _hp_pct(a)
            w = s32(w + jdiv(mul(jdiv(mul(w, m["field_209"][26]), 100), p), 100))
        if m["field_209"][27] > 0:
            p = s32(100 - _hp_pct(a))
            w = s32(w + jdiv(mul(jdiv(mul(w, m["field_209"][27]), 100), p), 100))
        power = max(64, s32(s32(lv + st + st + st) << 2))
    else:
        w = stat(bt, a, 3, 2)
        power = s32(a["field_702"] << 6)
    if pct > 0:
        power = jdiv(mul(power, pct), 100)
    elem, race = a["field_719"], a["field_720"]
    if (a["field_724"] & 0x40000) == 0 or a["field_687"] == 1:
        if a["field_719"] == 0:
            elem |= a["field_709"][0]
        if a["field_720"] == 0:
            race |= a["field_710"][0]
    e = element_point(bt, t, elem)
    neg = e < 0
    e = abs(e)
    rp = race_point(t, race)
    d = s32(w << 6)
    spread = max(128, jdiv(d, 20))
    df = s32(t["field_704"] << 6)
    if t["field_721"] & 0x4000:
        df >>= 1
    if t["field_722"] & 0x80000:
        df >>= 1
    if t["field_721"] & 48:
        d = s32(d << 1)
        df = 0
    d = jdiv(mul(d, a["field_739"]), 32)
    if a["field_724"] & 0x10000000:
        d = jdiv(mul(d, a["field_761"][42]), 100)
    if (a["field_724"] & 0x2000000) == 0:
        d = s32(d + bt.rand(spread))
    if (a["field_722"] & 0x4000) == 0:
        d = jdiv(mul(max(0, s32(d - df)), t["field_740"]), 32)
        if not neg or (neg and t["field_741"] > 100):
            d = jdiv(mul(d, t["field_741"]), 100)
        if t["field_687"] == 0:
            v = stat(bt, t, -1, 7)
            d = jdiv(mul(d, max(0, 256 - v)), 256)
        if t["field_724"] & 0x10000000:
            d = jdiv(mul(d, t["field_761"][43]), 100)
    if a["field_724"] & 1024:
        d = jdiv(mul(d, 150), 100)
    d = jdiv(mul(jdiv(mul(d, e), 16), rp), 16)
    d = revision(bt, a, d, True)
    # back-row halving (IsAtkRangeBack inlined)
    penalty = None
    if a["field_687"] == 0:
        if a["field_748"] == -1:
            n = 0
            for h in range(2):
                if a["field_746"][h] > 0 and a["field_747"][h] > 0 and bt.item(a["field_746"][h])["field_269"] & 32:
                    n += 1
            if (a["field_744"] and n == 2) or (not a["field_744"] and n > 0):
                penalty = False
        elif a["field_750"] != 0 and bt.item(a["field_750"])["field_269"] & 32:
            penalty = False
        if penalty is None and a["field_685"]["field_206"] & 16:
            penalty = False
    if penalty is None:
        penalty = (a["field_723"] & 8192) == 0 and (a["field_722"] & 33792) == 0 and not equip_flag(bt, a, 8192)
    if penalty:
        if a["field_716"] == 1:
            d >>= 1
        if t["field_716"] == 1:
            d >>= 1
    if t["field_722"] & 0x100000:
        d >>= 1
    d = mul(d, power) >> 12
    if a["field_721"] & 32:
        d = 1
    if d <= 0:
        d = 0
    return -d if neg else d


def clamp_hp_delta(bt: MBattle, a: dict):
    """``c.z(Lb;)V``: |delta| <= 9999, or with break-limit (flags bit16) 9999 + excess/2, max 99999 (= Android)."""
    v = abs(a["field_726"])
    sign = -1 if a["field_726"] < 0 else 1
    if bt.flags & 0x10000:
        if v > 9999:
            v = 9999 + jdiv(v - 9999, 2)
        if v > 99999:
            v = 99999
    elif v > 9999:
        v = 9999
    a["field_726"] = s32(v * sign)


def add_hp(bt: MBattle, a: Optional[dict], v: int):
    """``c.d(Lb;I)V`` (AddDamageHP): result |= 0x11 (|8 when damage), pending += v, clamp."""
    if a is None:
        return
    a["field_723"] = s32(a["field_723"] | 17)
    if v < 0:
        a["field_723"] = s32(a["field_723"] | 8)
    a["field_726"] = s32(a["field_726"] + v)
    clamp_hp_delta(bt, a)


def add_mp(bt: MBattle, a: Optional[dict], v: int):
    """``c.e(Lb;I)V`` (AddDamageMP): result |= 0x21; pending MP += v; clamps the *HP* delta to
    +-9999 (the same slip as Android's AddDamageMP)."""
    if a is None:
        return
    a["field_723"] = s32(a["field_723"] | 33)
    if v < 0:
        a["field_723"] = s32(a["field_723"] | 8)
    a["field_728"] = s32(a["field_728"] + v)
    if a["field_726"] < -9999:
        a["field_726"] = -9999
    if a["field_726"] > 9999:
        a["field_726"] = 9999


# ------------------------------------------------------------ targets ---

def build_targets(bt: MBattle, a: Optional[dict]):
    """``c.y(Lb;)V`` (class_16.method_695): the resolved target list ``c.c`` / ``c.ao``.

    Each selected target (``c.d``) is replaced by its cover substitute (``c.e``)
    when result bit2 is set; unless flags bit9, every target records the
    attacker (``field_789``), its action (``field_790`` <- ``field_772``) and
    ability id (``field_791`` <- ``field_779``).  (= Android SetTargetList.)
    """
    bt.targets = [bt.cover[i] if x["field_723"] & 4 else x for i, x in enumerate(bt.selected)]
    if (bt.flags & 512) == 0 and a is not None:
        for x in bt.targets:
            x["field_789"] = a
            x["field_790"] = a["field_772"]
            x["field_791"] = a["field_779"]


def live_targets(bt: MBattle) -> int:
    """``c.c()I`` (class_16.method_697): selected targets not dead/stone (status 0xc0) nor
    hidden/jumping (state 0xc00)."""
    return sum(1 for x in bt.selected
               if x is not None and (x["field_721"] & 192) == 0 and (x["field_722"] & 3072) == 0)


def split_damage(side: int, v: int, n: int) -> int:
    """``c.a(III)I`` (class_16.method_696) = Android CalcTargetDivDamage: x1/2 on the party,
    x(300 + 700/n)/1000 on enemies."""
    if n <= 1:
        return v
    f = 500 if side == 0 else 300 + jdiv(700, n)
    return jdiv(mul(v, f), 1000)


# ------------------------------------------------------- normal attack ---

def _evades(t: dict) -> bool:
    """Auto-miss states (0x808) or an image absorbing the swing (state bit2, ``field_761[11]``)."""
    if t["field_722"] & 2056:
        return True
    if t["field_722"] & 4:
        t["field_761"][11] = s32(t["field_761"][11] - 1)
        if t["field_761"][11] <= 0:
            t["field_722"] = s32(t["field_722"] & -5)
        return True
    return False


def physical_hit(bt: MBattle, a: dict, t: dict) -> bool:
    """Inlined IsPhysicAttackHit: ``(HIT - EVA' + 148) * 10000 / 255`` [>>1 blind] >= Rand(10000).

    EVA' = EVA/2 against a blind target; sure hit for attacker state bit13 or a
    target with status 0x2000030; boss-proof (act bit13 vs ``field_717``) and
    Float-proof (act bit14 vs status bit13) attacks miss without a draw. (= Android)
    """
    if (a["field_724"] & 8192 and t["field_717"] != 0) or (a["field_724"] & 16384 and t["field_721"] & 8192):
        return False
    if a["field_722"] & 8192:
        return True
    if t["field_721"] & 48 or t["field_721"] & 0x2000000:
        return True
    eva = t["field_705"]
    if t["field_721"] & 4:
        eva = jdiv(eva, 2)
    hit = jdiv(mul(s32(a["field_703"] - eva + 148), 10000), 255)
    if a["field_721"] & 4:
        hit >>= 1
    return hit >= bt.rand(10000)


def _mark_hit(t: dict, a: dict, bit: int):
    t["field_758"] = s32(t["field_758"] | bit)
    if a["field_687"] == 0:
        t["field_758"] = s32(t["field_758"] | 128)
    elif a["field_687"] == 1:
        t["field_758"] = s32(t["field_758"] | 256)


def normal_attack(bt: MBattle, a: dict, heal: bool = False):
    """``c.b(Lb;Z)V`` (class_16.method_711, SetNormalPhysicAttack) over the target list.

    Per target: auto-miss / image, hit roll, :func:`phys_damage` at 100 %,
    healing swing (``heal`` or act 0x20040, not against undead), drain
    (element 0x100 or act 0x10080; undead reverses it), MP variant (act bit5),
    HP-absorb (member modifier 3) and damage-to-MP (modifier 4), wake on hit,
    weapon on-hit status (act bit12: Rand(99) < ``field_712``).
    Mobile vs Android: same rule (``ffd.battle.physical.set_normal_physic_attack``).
    """
    build_targets(bt, a)
    for t in bt.targets:
        if _evades(t):
            t["field_723"] = s32(t["field_723"] | 2)
            continue
        if a["field_722"] & 1024:
            t["field_758"] = s32(t["field_758"] | 64)
        if not physical_hit(bt, a, t):
            t["field_723"] = s32(t["field_723"] | 2)
            continue
        _mark_hit(t, a, 1)
        dmg = phys_damage(bt, a, t, 100)
        if (heal or a["field_724"] & 0x20040) and (t["field_710"][1] & 128) == 0:
            dmg = s32(-dmg)
        drainer = None
        elem = a["field_719"] if a["field_719"] != 0 else a["field_709"][0]
        if a["field_724"] & 65664:
            elem |= 256
        if (elem & 256) == 0:
            recv = t
        else:
            if t["field_710"][1] & 128:
                drainer, recv = t, a
            else:
                drainer, recv = a, t
            if a["field_724"] & 32:
                v = min(abs(dmg), max(0, s32(recv["field_696"] + recv["field_729"])))
                dmg = -v if dmg < 0 else v
        if recv["field_722"] & 0x1000000:
            dmg = 0
        if (a["field_724"] & 32) == 0:
            if dmg < 0:
                v = max(0, abs(dmg))
            else:
                v = min(max(0, s32(recv["field_694"] + recv["field_727"])), abs(dmg))
            v = s32(v * (-1 if dmg < 0 else 1))
            add_hp(bt, drainer, v)
            add_hp(bt, recv, s32(-dmg))
            if (a["field_723"] & 0x8000000) == 0 and a["field_684"] != recv["field_684"] \
                    and a["field_687"] != recv["field_687"]:
                if a["field_687"] == 0 and a["field_724"] & 32768 and v != 0 and a["field_685"]["field_209"][3] > 0:
                    k = a["field_685"]["field_209"][3]
                    v = s32(min(recv["field_694"], abs(jdiv(mul(dmg, k), 100))) * (-1 if dmg < 0 else 1))
                    if a is not recv:
                        add_hp(bt, a, v)
                    elif a is not drainer:
                        add_hp(bt, a, s32(-v))
                if recv["field_687"] == 0 and dmg > 0 and recv["field_685"]["field_209"][4] > 0:
                    k = recv["field_685"]["field_209"][4]
                    add_mp(bt, recv, max(1, jdiv(mul(dmg, k), 100)))
        else:
            add_mp(bt, drainer, dmg)
            add_mp(bt, recv, s32(-dmg))
        if t["field_723"] & 16 and t["field_721"] & 3072:
            t["field_730"] = s32(t["field_730"] | 3072)
        if a["field_724"] & 4096 and s32(t["field_694"] + t["field_726"]) > 0 and (a["field_722"] & 0x40000000) == 0:
            if ((t["field_721"] & 192) == 0 and (t["field_722"] & 3072) == 0 and t["field_717"] == 0
                    and (a["field_711"] & t["field_713"]) == 0 and (a["field_711"] & -257 & t["field_721"]) == 0
                    and a["field_712"] > 0 and bt.rand(99) < a["field_712"]
                    and (t["field_687"] == 1 or (t["field_723"] & 0x300000) == 0)):
                t["field_723"] = s32(t["field_723"] | 129)
                mask = a["field_711"]
                if recv["field_687"] == 1:
                    mask &= -8193
                t["field_732"] = s32(t["field_732"] | mask)
                a["field_725"] = s32(a["field_725"] | mask)
        if not a["field_808"]:
            for x in (recv, drainer):
                if x is not None:
                    x["field_723"] = s32(x["field_723"] | 0x20000000)


# ------------------------------------------------------ magic / abilities ---

def magic_power(bt: MBattle, a: dict, use_int: bool) -> int:
    """``c.a(Lb;Z)I`` (class_16.method_714): party ``((LV + 2*X) << 6) / 9 + 64``,
    enemies ``max(X, 1) << 4``; X = INT or MND with side modifier 4."""
    x = stat(bt, a, 4, 3 if use_int else 4)
    if a["field_687"] == 0:
        return s32(jdiv(s32(s32(stat(bt, a, 0, 0) + x + x) << 6), 9) + 64)
    return s32(max(x, 1) << 4)


def _mdef_reduce(bt: MBattle, t: dict, d: int, neg: bool) -> int:
    mdef = 0 if t["field_721"] & 32 else t["field_706"]
    d = jdiv(mul(d, 255 - min(255, mdef)), 255)
    if not neg or (neg and t["field_742"] > 100):
        d = jdiv(mul(d, t["field_742"]), 32)
    if t["field_687"] == 0:
        v = s32(stat(bt, t, 4, 3) + stat(bt, t, 4, 4))
        d = jdiv(mul(d, max(0, 512 - v)), 512)
    return d


def spell_attack(bt: MBattle, a: dict, use_int: bool, heal: bool, power: int):
    """``c.a(Lb;ZZI)V`` (class_16.method_712, SetNormalMagicAttack): fixed-power spell over the
    target list (element/race overrides ``field_719``/``field_720``), Rand(spread) unless act bit25.

    Mobile vs Android: same formula (``ffd.battle.magic.set_normal_magic_attack``).
    """
    build_targets(bt, a)
    for t in bt.targets:
        if ((a["field_724"] & 8192 and t["field_717"] != 0) or (a["field_724"] & 16384 and t["field_721"] & 8192)
                or t["field_722"] & 3072):
            t["field_723"] = s32(t["field_723"] | 2)
            continue
        _mark_hit(t, a, 2)
        if a["field_809"]:
            d = s32(t["field_694"] - 1)
        else:
            mp = magic_power(bt, a, use_int)
            e = element_point(bt, t, a["field_719"])
            neg = e < 0
            e = abs(e)
            rp = race_point(t, a["field_720"])
            v = s32(power << 6)
            if (a["field_724"] & 0x2000000) == 0:
                v = s32(v + bt.rand(max(128, jdiv(v, 20))))
            v = asr(mul(jdiv(mul(jdiv(mul(v, e), 16), rp), 16), mp), 6)
            if a["field_687"] != t["field_687"] and (a["field_722"] & 16384) == 0:
                v = _mdef_reduce(bt, t, v, neg)
            v = asr(revision(bt, a, v, False), 6)
            if v <= 0:
                v = 0
            v = jdiv(mul(v, t["field_743"]), 100)
            d = v if neg else s32(-v)
        if (heal or a["field_724"] & 64) and (t["field_710"][1] & 128) == 0:
            d = s32(-d)
        drainer, recv = None, t
        if a["field_719"] & 256:
            if t["field_710"][1] & 128:
                drainer, recv = t, a
            else:
                drainer = a
        add_hp(bt, drainer, s32(-d))
        add_hp(bt, recv, d)
        if not a["field_808"]:
            for x in (recv, drainer):
                if x is not None:
                    x["field_723"] = s32(x["field_723"] | 0x20000000)


def magic_hit(bt: MBattle, a: dict, t: dict, retry: bool) -> bool:
    """``c.a(Lb;Lb;Z)Z`` (class_16.method_713, IsMagicHit) for the attacker's ability ``field_779``.

    Hit iff ``(HIT - MEVA') * 100 + (HIT - MEVA') * X / 2 >= Rand(9999)`` with X = level
    (INT / MND for status kinds 1 / 2, record ``field_159[3]``), MEVA' halved when blind;
    automatic hits: kind 5 (``field_159[9]``), record flag 4, attacker state bit13, same
    side, and (first try only) a target with state bit5 vs record flag 1.
    """
    m = bt.spell(a["field_779"])
    if a["field_724"] & 8192 and t["field_717"] != 0:
        return False
    if a["field_724"] & 16384 and t["field_721"] & 8192:
        return False
    if t["field_722"] & 3088 and (m["field_164"] & 128) == 0:
        return False
    if t["field_721"] & 128 and not (m["field_162"] == 2 and m["field_163"] & 128):
        return False
    if t["field_721"] & 64 and not (m["field_162"] == 2 and m["field_163"] & 64):
        return False
    if t["field_717"] != 0 and (m["field_158"] & 8) == 0:
        return False
    if m["field_164"] & 8 and t["field_721"] & 8192:
        return False
    if m["field_159"][9] == 5:
        return True
    if m["field_164"] & 4 or a["field_722"] & 8192 or a["field_687"] == t["field_687"]:
        return True
    if not retry and t["field_722"] & 32 and m["field_164"] & 1:
        return True
    x = stat(bt, a, 0, 0)
    if m["field_159"][3] == 1:
        x = stat(bt, a, 4, 3)
    elif m["field_159"][3] == 2:
        x = stat(bt, a, 4, 4)
    meva = t["field_707"]
    if t["field_721"] & 4:
        meva >>= 1
    d = s32(m["field_155"] - meva)
    return s32(mul(d, 100) + jdiv(mul(d, x), 2)) >= bt.rand(9999)


def select_hand(bt: MBattle, a: Optional[dict], hand: int):
    """``c.i(Lb;I)V`` (class_16.method_749, SetUseWeaponParam): load the hand's weapon
    parameters from the member (``field_213``.. per hand, ``field_212[7..8]`` etc. for both)."""
    if a is None:
        return
    h = hand
    a["field_724"] = s32(a["field_724"] & -196609)
    a["field_748"] = hand
    if hand == -1:
        h = 0
        other = 0 if (a["field_745"] + 1) & 1 else 1
        if a["field_747"][other] != 0:
            h = 1
    a["field_749"] = 0 if (a["field_745"] + h) & 1 else 1
    if a["field_721"] & 48:
        a["field_750"] = 0
    else:
        k = a["field_749"]
        a["field_750"] = a["field_746"][k] if a["field_747"][k] != 0 else 0
        if a["field_750"] != 0 and a["field_724"] & 32768:
            it = bt.item(a["field_750"])
            if it["field_269"] & 2048:
                a["field_724"] = s32(a["field_724"] | 131072)
            if it["field_269"] & 4096:
                a["field_724"] = s32(a["field_724"] | 65536)
    k = a["field_749"]
    if a["field_687"] == 0:
        m = a["field_685"]
        if hand == -1 or (k != 0 and k != 1):
            a["field_701"], a["field_703"] = m["field_212"][7], m["field_212"][8]
            a["field_711"], a["field_712"] = m["field_223"], 0
            a["field_709"][0], a["field_710"][0] = m["field_221"][0], m["field_222"][0]
            return
        a["field_701"], a["field_703"] = m["field_213"][k], m["field_214"][k]
        a["field_711"], a["field_712"] = m["field_217"][k], m["field_218"][k]
        a["field_709"][0], a["field_710"][0] = m["field_215"][k], m["field_216"][k]


def ability_damage(bt: MBattle, a: dict, t: dict) -> int:
    """``c.a(Lb;Lb;)I`` (class_16.method_715, CalcMagicDmg) for ability ``field_779``;
    negative = damage (the caller negates).

    Base by kind ``field_159[3]``: 1/2 power x hits (INT / MND scaling via
    :func:`magic_power`, or item power ``field_264`` << 4 when used as an item),
    3/4/5 % of max HP / HP / lost HP of the caster or (``field_159[2]`` = 2) the
    target, 6 fixed, 7 Rand(p) + q, 8 a weapon strike at p % (:func:`phys_damage`).
    """
    m = bt.spell(a["field_779"])
    if a["field_809"]:
        return s32(-(t["field_694"] - 1))
    f164 = m["field_164"]
    if f164 & 1024:
        a["field_722"] = s32(a["field_722"] | 32768)
    if f164 & 16:
        a["field_722"] = s32(a["field_722"] | 16384)
    if f164 & 32:
        a["field_724"] = s32(a["field_724"] | 33554432)
    e = element_point(bt, t, m["field_161"])
    neg = e < 0
    e = abs(e)
    src = t if m["field_159"][2] == 2 else a
    kind, p, q = m["field_159"][3], m["field_159"][4], m["field_159"][5]
    v = 0
    if kind in (1, 2):
        v = p
        if q > 0:
            v = mul(v, q)
    elif kind == 3:
        v = jdiv(mul(src["field_693"], p), 100)
    elif kind == 4:
        v = jdiv(mul(src["field_694"], p), 100)
    elif kind == 5:
        v = jdiv(mul(s32(src["field_693"] - src["field_694"]), p), 100)
    elif kind == 6:
        v = mul(p, q)
    elif kind == 7:
        v = s32(bt.rand(max(p, 0)) + q)
    elif kind == 8:
        select_hand(bt, a, a["field_748"])
        v = abs(phys_damage(bt, a, t, p))
        if q > 0:
            v = jdiv(mul(v, q), 100)
    pw = 64
    if kind in (1, 2):
        if a["field_778"] == 2:
            pw = s32(max(1, bt.item(a["field_780"])["field_264"]) << 4)
        else:
            pw = magic_power(bt, a, kind == 1)
    v = s32(v << 6)
    if kind != 8 and (f164 & 32) == 0 and (a["field_724"] & 33554432) == 0:
        v = s32(v + bt.rand(max(128, jdiv(v, 20))))
    d = asr(mul(jdiv(mul(v, e), 16), pw), 6)
    if (a["field_687"] != t["field_687"] and (f164 & 16) == 0 and (a["field_722"] & 16384) == 0
            and kind != 6 and kind != 8 and m["field_159"][1] != 3):
        d = _mdef_reduce(bt, t, d, neg)
    if m["field_150"] != 0 and kind in (1, 2) and a["field_778"] != 2:
        d = revision(bt, a, d, False)
        if m["field_150"] in (1, 2):
            d = mod_up(a, d, 24)
    if kind != 8 and a["field_687"] != t["field_687"] and t["field_722"] & 0x100000:
        d >>= 1
    d >>= 6
    if (f164 & 256) == 0:
        n = live_targets(bt)
        if n > 0:
            d = split_damage(t["field_687"], d, n)
    if d < 0:
        d = 0
    d = jdiv(mul(d, t["field_743"]), 100)
    return d if neg else s32(-d)


# ---------------------------------------------------- SetMagicDamage ---

class NullAnimation(Exception):
    """The original dereferences the target's animation object (``b.field_816``) here."""


def add_status(mask: int, t: dict, force: bool) -> bool:
    """``c.a(ILb;Z)Z`` (class_16.method_717, CalcAddStatus): queue statuses into ``field_732``.

    Forced (special 5) always; otherwise blocked by state bit16, Float stripped on
    enemies, then minus the immunity mask ``field_713``.  (= Android calc_add_status)
    """
    if force:
        t["field_732"] = s32(t["field_732"] | mask)
        t["field_723"] = s32(t["field_723"] | 129)
        return True
    if t["field_722"] & 65536:
        t["field_723"] = s32(t["field_723"] | 2)
        return False
    if t["field_687"] == 1:
        mask &= -8193
    mask &= ~t["field_713"]
    if mask:
        t["field_732"] = s32(t["field_732"] | mask)
        t["field_723"] = s32(t["field_723"] | 129)
        return True
    t["field_723"] = s32(t["field_723"] | 2)
    return False


def dispel(t: dict):
    """``c.B(Lb;)V`` (class_16.method_718): special 4 — strip Berserk-type status 0x200, the
    buff states 0xbc and their timers; speed / attack / defence factors back to 16 / 32."""
    t["field_721"] = s32(t["field_721"] & -513)
    t["field_722"] = s32(t["field_722"] & -189)
    for k in (6, 7, 8, 9, 11, 12, 13, 14, 1, 2, 3, 4):
        t["field_761"][k] = 0
    t["field_737"] = 16
    t["field_739"] = 32
    t["field_740"] = 32
    t["field_742"] = 32


def rebuild_side_mods(bt: MBattle):
    """``c.N()V`` (class_16.method_816): recompute the side modifier tables from every
    present actor with an active field ability (state bit21, ability ``field_792``).

    Record: ``field_159[6]`` modifier mask (6 bits), ``[4]`` value (``[5]`` for
    modifiers 1-2 when > 0), ``[1]`` 1 = negative, ``[2]`` 2 = the opposing side;
    flag 0x800 writes the second table.  The strongest |value| wins; the second
    table is then added in, and the regen timers [12]/[13] restart at speed*4 when
    no HP/MP regen modifier remains.
    """
    for i in range(12):
        bt.side[i] = 0
        bt.side2[i] = 0
    for x in bt.actors:
        if x["field_683"] and x["field_722"] & 0x200000:
            m = bt.spell(x["field_792"])
            mask, p, q, neg, whose = m["field_159"][6], m["field_159"][4], m["field_159"][5], m["field_159"][1], m["field_159"][2]
            for k in range(6):
                if mask & (1 << k):
                    sd = x["field_687"]
                    if whose == 2:
                        sd = (sd + 1) & 1
                    idx = k + sd * 6
                    arr = bt.side2 if m["field_164"] & 2048 else bt.side
                    v = q if (q > 0 and k in (1, 2)) else p
                    if v > abs(arr[idx]):
                        arr[idx] = s32(-v) if neg == 1 else v
    for i in range(12):
        bt.side[i] = s32(bt.side[i] + bt.side2[i])
    if bt.side[1] == 0 and bt.side[7] == 0:
        bt.side[12] = jdiv(s32(bt.speed << 4), 4)
    if bt.side[2] == 0 and bt.side[8] == 0:
        bt.side[13] = jdiv(s32(bt.speed << 4), 4)


def _hp_effect(bt: MBattle, a: dict, t: dict, m: dict):
    d = ability_damage(bt, a, t)
    drainer, recv = None, t
    if m["field_164"] & 2:
        if t["field_710"][1] & 128:
            drainer, recv = t, a
        else:
            drainer = a
        if d < 0:
            d = max(d, s32(-max(0, s32(recv["field_694"] + recv["field_727"]))))
    r1 = r2 = 0
    mode = m["field_159"][1]
    if mode == 1:
        r1 = r2 = 25
    elif mode == 2:
        recv, drainer = drainer, recv
        r1 = r2 = 25
    elif mode == 3:                              # "leave x HP": damage down to x
        d = max(abs(d), 1)
        if d < recv["field_694"]:
            recv["field_810"] = True
            recv["field_811"] = d
            d = s32(-(recv["field_694"] - d))
        else:
            d = 0
        r1 = r2 = 536870937
    elif mode == 4:
        if drainer is None:
            drainer = a
        a["field_723"] = s32(a["field_723"] | 2049)
        t["field_723"] = s32(t["field_723"] | 25)
    if recv is not None:
        recv["field_726"] = s32(recv["field_726"] + d)
        recv["field_723"] = s32(recv["field_723"] | r1)
        clamp_hp_delta(bt, recv)
    if drainer is not None:
        if m["field_164"] & 2 or ((drainer["field_710"][1] & 128) == 0 and mode != 4):
            drainer["field_726"] = s32(drainer["field_726"] - d)
        else:
            drainer["field_726"] = s32(drainer["field_726"] + d)
        drainer["field_723"] = s32(drainer["field_723"] | r2)
        clamp_hp_delta(bt, drainer)
    if not a["field_808"]:
        for x in (recv, drainer):
            if x is not None:
                x["field_723"] = s32(x["field_723"] | 0x20000000)


def _clamp999(x: dict):
    if x["field_726"] < -999:
        x["field_726"] = -999
    if x["field_726"] > 999:
        x["field_726"] = 999


def _mp_effect(bt: MBattle, a: dict, t: dict, m: dict):
    d = ability_damage(bt, a, t)
    drainer, recv = None, t
    if m["field_164"] & 2:
        if t["field_710"][1] & 128:
            drainer, recv = t, a
        else:
            drainer = a
        if d < 0:
            d = max(d, s32(-max(0, s32(recv["field_696"] + recv["field_729"]))))
    r1 = r2 = 0
    mode = m["field_159"][1]
    if mode == 1:
        r1 = r2 = 41
    elif mode == 2:
        recv, drainer = drainer, recv
        r1 = r2 = 41
    elif mode == 3:
        d = max(abs(d), 1)
        d = s32(-(recv["field_696"] - d)) if d < recv["field_696"] else 0
        r1 = r2 = 536870953
    elif mode == 4:
        if drainer is None:
            drainer = a
        a["field_723"] = s32(a["field_723"] | 1)
        t["field_723"] = s32(t["field_723"] | 41)
    if recv is not None:
        recv["field_728"] = s32(recv["field_728"] + d)
        recv["field_723"] = s32(recv["field_723"] | r1)
        _clamp999(recv)
    if drainer is not None:
        if (m["field_164"] & 2 or (drainer["field_710"][1] & 128) == 0) and mode != 4:
            drainer["field_728"] = s32(drainer["field_728"] - d)
        else:
            drainer["field_728"] = s32(drainer["field_728"] + d)
        drainer["field_723"] = s32(drainer["field_723"] | r2)
        _clamp999(drainer)
    if not a["field_808"]:
        for x in (recv, drainer):
            if x is not None:
                x["field_723"] = s32(x["field_723"] | 0x20000000)


def timed_status(bt: MBattle, t: dict, k: int, time: int, n: int) -> bool:
    """Inlined CalcMagicStatus: queue timed status k (``field_734`` / ``field_735[k]``).

    Blocked by the timed immunity ``field_714``; duration halved on multi-target
    casts (except k 17); k 0 not on enemies / Float-immune; k 16 rolls
    Rand(100) <= time and sets result bit30.
    """
    if t["field_714"] & (1 << k):
        return False
    d = time
    if n >= 2:
        d = jdiv(time, 2)
    if k == 0:
        if t["field_687"] == 1 or t["field_713"] & 8192:
            return False
    elif k == 16:
        if time < bt.rand(100):
            return False
        t["field_723"] = s32(t["field_723"] | 0x40000000)
    elif k == 17:
        d = time
    t["field_734"] = s32(t["field_734"] | (1 << k))
    t["field_735"][k] = d
    return True


def magic_damage(bt: MBattle, a: dict, t: dict):
    """``c.a(Lb;Lb;)V`` (class_16.method_720, SetMagicDamage): apply ability ``field_779`` to t.

    Order: break-limit flag (record flag 0x40), item-revival special case, hit
    marks, special ``field_159[9]`` (1 HP 9999, 2 MP 999, 3 both, 4 dispel),
    effect ``field_159[0]`` (1 HP, 2 MP, 3 field ability + side modifiers, 4 barrier,
    5 field element), status ``field_162`` (1 add, 2 remove, 3 one random of the
    mask), then the timed statuses of mask ``field_159[7]`` for ``field_159[8]``.
    """
    m = bt.spell(a["field_779"])
    if m["field_164"] & 64:
        bt.flags = s32(bt.flags | 65536)
    if a["field_778"] == 1 and m["field_164"] & 512 and t["field_724"] & 1048576:
        t["field_728"] = m["field_154"]
        t["field_723"] = s32((t["field_723"] | 41) & -2049)
        if t.get("field_816") is None:
            raise NullAnimation("b.field_816 is null (animation hook a.g(8))")
        t["field_724"] = s32(t["field_724"] | 1048576)
        return
    t["field_758"] = s32(t["field_758"] | 2)
    if m["field_150"] == 3:
        t["field_758"] = s32(t["field_758"] | 4)
    if a["field_687"] == 0:
        t["field_758"] = s32(t["field_758"] | 128)
    elif a["field_687"] == 1:
        t["field_758"] = s32(t["field_758"] | 256)
    if m["field_170"] & 1024:
        t["field_723"] = s32(t["field_723"] | 512)
    t["field_759"] = m["field_161"]
    sp = m["field_159"][9]
    if sp == 1:
        t["field_726"] = 9999
        t["field_723"] = s32(t["field_723"] | 25)
    elif sp == 2:
        t["field_728"] = 999
        t["field_723"] = s32(t["field_723"] | 41)
    elif sp == 3:
        t["field_726"] = 9999
        t["field_728"] = 999
        t["field_723"] = s32(t["field_723"] | 57)
    elif sp == 4:
        dispel(t)
        t["field_723"] = s32(t["field_723"] | 257)
    eff = m["field_159"][0]
    if eff == 1:
        _hp_effect(bt, a, t, m)
    elif eff == 2:
        _mp_effect(bt, a, t, m)
    elif eff == 3:
        a["field_792"] = a["field_779"]
        a["field_722"] = s32(a["field_722"] | 2097152)
        a["field_723"] = s32(a["field_723"] | 2048)
        rebuild_side_mods(bt)
    elif eff == 4:
        t["field_736"] = a["field_779"]
    elif eff == 5:
        bt.field_magic = a["field_779"]
        bt.flags = s32(bt.flags | 2)
    mode = m["field_162"]
    if mode == 1:
        add_status(m["field_163"], t, sp == 5)
    elif mode == 2:
        t["field_730"] = s32(t["field_730"] | m["field_163"])
        t["field_723"] = s32(t["field_723"] | 65)
    elif mode == 3:
        bits = [b for b in range(16) if m["field_163"] & (1 << b)]
        if bits:
            pick = bt.rand(len(bits))
            add_status(m["field_163"] & (1 << bits[pick]), t, sp == 5)
    n = 1
    if (m["field_164"] & 256) == 0:
        n = live_targets(bt)
    for k in range(18):
        if m["field_159"][7] & (1 << k):
            if timed_status(bt, t, k, m["field_159"][8], n):
                t["field_723"] = s32((t["field_723"] | 257) & -3)
            else:
                t["field_723"] = s32(t["field_723"] | 2)


def magic_attack(bt: MBattle, a: dict):
    """``c.D(Lb;)V`` (class_16.method_721): target list, then per selected target
    :func:`magic_hit` -> result bit0 + :func:`magic_damage`, else result bit1 (no reflection)."""
    build_targets(bt, a)
    for t in bt.selected:
        if magic_hit(bt, a, t, False):
            t["field_723"] = s32(t["field_723"] | 1)
            magic_damage(bt, a, t)
        else:
            t["field_723"] = s32(t["field_723"] | 2)
