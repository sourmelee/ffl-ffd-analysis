"""FFL Mobile character progression — level, job status, abilities, equipment totals.

Line-level transcriptions of the jar's ``GameClass`` (``j``) routines, verified
under the JVM oracle (``tools/mobile_oracle.py progression``):

====================  ===================  =============================================
model                 jar (this build)     decompile name
====================  ===================  =============================================
:func:`level_for_exp` ``j``                ``class_20.method_922``
:func:`job_status`    ``j.a(Lm;Z)V``       ``class_20.method_907`` (SetJobStatus)
:func:`equip_status`  —                    ``class_20.method_918`` (SetMemberEquipStatus)
:func:`add_ability`   —                    ``class_20.method_917`` (AddMemberSlotAbility)
:func:`magic_learned` —                    ``class_20.method_999``
====================  ===================  =============================================

A member is a dict keyed by the decompile's ``class_7`` field names
(``field_171`` … ``field_240``); :data:`MEMBER_NAMES` gives the meanings.

**Mobile vs Android** (``ffd.jobs.progression.job_status_values``,
``ffd.battle.derive.member_equip_status`` — both ARM-verified): the same
algorithm and the same fixed-point form, but Mobile caps the five attributes at
**99** where Android caps them at 255 (and Android adds ``param_limit_adjust``,
"above 99 counts half", when copying them into the battle actor); each item's
stat bonus is clamped to 1..99 on Mobile (1..255 on Android). The modifier
block (ability f48/f49, item body 41/42) is summed except kinds 26/27, which
keep the maximum — on both platforms.

**Build note.** The research decompile (``Mobile/Decompiled_Java_Classes``) is
an *older* build than the jar: it lacks the per-item 99 clamp, the 26/27
maximum rule, the ``ability f47 & 4`` test in :func:`add_ability` and has a
25-entry modifier block (32 here). The models follow the jar (oracle-verified).
"""

from __future__ import annotations

from typing import Sequence


def _cdiv(a: int, b: int) -> int:
    """Java int division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _s8(v: int) -> int:
    v &= 0xFF
    return v - 256 if v & 0x80 else v


#: class_7 (MEMBER_STATUS, jar class ``m``) field meanings — HIGH where a model
#: below reads/writes them under oracle verification, MED otherwise.
MEMBER_NAMES = {
    "field_171": "name", "field_172": "member id (0..19)", "field_173": "chara_set f173 (graphics variant)",
    "field_174": "side mask (1 Light, 2 Dark)", "field_175": "dominant hand (0/1)", "field_176": "job",
    "field_177": "EXP", "field_178": "max-HP bonus (saved, 14 bits)", "field_179": "max-MP bonus (saved, 10 bits)",
    "field_180": "flat bonuses x7 (chara_set: HP MP STR SPD VIT INT MND)", "field_181": "equipment x5 (R, L, head, body, accessory)",
    "field_182": "equipment lock bits", "field_183": "learned magic bits (256)", "field_184": "learned ability bits (128)",
    "field_185": "ability selection mask", "field_186": "gfx (default)", "field_187": "gfx palette (default)",
    "field_188": "field animation record (boot §19)", "field_189": "gfx base", "field_190": "gfx palette", "field_191": "chara_set flags",
    "field_192": "custom gfx on", "field_196": "hero byte (saved)", "field_197": "job levels x20",
    "field_198": "job level caps x20", "field_199": "job points x20", "field_200": "level - 1",
    "field_201": "HP", "field_202": "MP", "field_203": "status word", "field_204": "ability flags A (|= ability f45)",
    "field_205": "job equip mask (|= ability f44)", "field_206": "ability flags B (bit1 two-hand, bit2 dual wield, bit3 Recollect, bit4 no back-row)",
    "field_207": "ability flags C", "field_208": "back row", "field_209": "modifier block x25",
    "field_210": "job stats without job-level bonus x7", "field_211": "job stats x7 (HP MP STR SPD VIT INT MND)",
    "field_212": "battle totals x13 (maxHP maxMP STR SPD VIT INT MND ATK HIT DEF EVA MDEF MEVA)",
    "field_213": "hand attack x2", "field_214": "hand hit x2", "field_215": "hand element x2", "field_216": "hand race-killer x2",
    "field_217": "hand on-hit status x2", "field_218": "hand on-hit chance x2", "field_219": "hand item id x2 (-1 none)",
    "field_220": "hand item type x2", "field_221": "elements x5 (attack, weak, half, null, absorb)",
    "field_222": "race x3 (killer, membership, resist)", "field_223": "on-hit status", "field_224": "status immunity",
    "field_225": "auto timed statuses", "field_226": "castable spells per category x20", "field_227": "command level words x20",
    "field_228": "castable spell bits (512)", "field_229": "innate ability count", "field_230": "innate abilities x6",
    "field_231": "ability slot count", "field_232": "slot abilities x6", "field_233": "applied ability count",
    "field_234": "applied abilities x128", "field_235": "battle command count", "field_236": "battle commands x64",
    "field_237": "-1 marker", "field_238": "x4 -1", "field_239": "x4 -1", "field_240": "x21 -1",
}


class Ctx:
    """What the progression routines read besides the member: tables and party state.

    ``items`` / ``magic`` / ``abilities`` / ``commands`` / ``jobs`` are the
    :mod:`ffd.mobile.tables` record dicts (decompile field names); ``levels``
    the §7 rows; ``magic_tree`` the §10 implication pairs.
    """

    def __init__(self, tables: dict, levels: Sequence[dict], magic_tree: bytes = b"",
                 side: int = 0, side_magic=None, side_abilities=None, unlocked_jobs: int = 0,
                 memory_pool=(0, 0, 0, 0, 0)):
        self.items = tables["items"]
        self.magic = tables["magic"]
        self.abilities = tables["abilities"]
        self.commands = tables["commands"]
        self.jobs = tables["jobs"]
        self.levels = list(levels)
        self.magic_tree = magic_tree
        self.side = side
        self.side_magic = side_magic or [bytes(32), bytes(32)]          # j.field_1000[side][32]
        self.side_abilities = side_abilities or [bytes(16), bytes(16)]  # j.field_1001[side][16]
        self.unlocked_jobs = unlocked_jobs                               # j.field_1002 bits (method_993)
        self.memory_pool = list(memory_pool)                             # j.field_1049[5]
        self.scratch_995 = [0] * 7                                       # j.field_995 (snapshot)

    def level_row(self, level: int, k: int) -> int:
        """``method_931``: row ``level`` of §7: k0 HP, k1 MP, k2 stat, k3 EXP threshold."""
        r = self.levels[level] if 0 <= level < len(self.levels) else {"hp": 0, "mp": 0, "stat": 0, "exp": 0}
        return (r["hp"], r["mp"], r["stat"], r["exp"])[k]

    def job_unlocked(self, j: int) -> bool:
        return 0 <= j < 20 and (self.unlocked_jobs >> j) & 1 == 1


# ------------------------------------------------------------------ level
def level_for_exp(ctx: Ctx, exp: int) -> int:
    """``method_922``: the highest level (0-based) whose §7 EXP threshold is reached (max 98)."""
    lv = 1
    while lv < 99 and exp >= ctx.level_row(lv, 3):
        lv += 1
    return lv - 1


# ----------------------------------------------------------- learned tests
def _bit(arr, i) -> int:
    return (arr[i // 8] >> (i % 8)) & 1


def magic_learned(ctx: Ctx, m: dict, mid: int) -> bool:
    """``method_999``: side-wide bit, member bit, or (categories 1..13) implied by
    a learned spell through the §10 pairs (recursive)."""
    if mid < 256 and _bit(ctx.side_magic[ctx.side], mid):
        return True
    if mid < 256:
        if _bit(m["field_183"], mid):
            return True
        rec = ctx.magic[mid] if mid < len(ctx.magic) else None
        if rec is not None and 0 < rec["field_150"] <= 13:
            t = ctx.magic_tree
            n = int.from_bytes(t[0:2], "big", signed=True) if len(t) >= 2 else 0
            p = 2
            for _ in range(n):
                a = int.from_bytes(t[p:p + 2], "big", signed=True)
                b = int.from_bytes(t[p + 2:p + 4], "big", signed=True)
                if mid == a and magic_learned(ctx, m, b):
                    return True
                p += 4
    return False


def ability_learned(ctx: Ctx, m: dict, aid: int) -> bool:
    """``method_1007``: side-wide or member ability bit (ids < 128)."""
    if aid >= 128:
        return False
    return bool(_bit(ctx.side_abilities[ctx.side], aid) or _bit(m["field_184"], aid))


# ------------------------------------------------------------- abilities
def _modifier(m: dict, kind: int, value: int):
    """Member modifier block ``field_209[kind]``: summed, except kinds 26 / 27 keep the maximum."""
    f = m["field_209"]
    if kind in (26, 27):
        f[kind] = max(f[kind], value)
    else:
        f[kind] = _s32(f[kind] + value)


def add_ability(ctx: Ctx, m: dict, aid: int):
    """``method_917``: apply ability ``aid`` (keeping only the best of a command family)."""
    if aid <= 0:
        return
    ab = ctx.abilities[aid]
    replaced = present = False
    if ab["field_42"] != 0:
        for k in range(m["field_233"]):
            if aid == m["field_234"][k]:
                present = True
                break
            other = ctx.abilities[m["field_234"][k]]
            if ab["field_42"] == other["field_42"]:
                replaced = True
                if ab["field_43"] > other["field_43"]:
                    m["field_234"][k] = aid
                break
            if ab["field_40"] == other["field_40"] and ab["field_41"] > other["field_41"]:
                replaced = True
                m["field_234"][k] = aid
    if present:
        return
    if not replaced and m["field_233"] < 128:
        m["field_234"][m["field_233"]] = aid
        m["field_233"] += 1
        replaced = True
    if not replaced:
        return
    m["field_205"] = _s32(m["field_205"] | ab["field_44"])
    m["field_204"] = _s32(m["field_204"] | ab["field_45"])
    m["field_206"] = _s32(m["field_206"] | ab["field_46"])
    m["field_207"] = _s32(m["field_207"] | ab["field_47"])
    for k in range(2):
        kind = ab["field_48"][k]
        if kind > 0:
            _modifier(m, kind, ab["field_49"][k])
    if ab["field_42"] > 0:
        cmd = ctx.commands[ab["field_42"]]
        for c in range(20):
            if (cmd["field_510"] >> c) & 1:
                m["field_227"][c] |= ab["field_43"]
        for a2 in range(3, len(ctx.abilities)):
            if ability_learned(ctx, m, a2) and a2 != aid:
                o = ctx.abilities[a2]
                if (o["field_47"] & 4) == 0 and ab["field_42"] == o["field_42"] and ab["field_36"] == o["field_36"]:
                    cmd2 = ctx.commands[o["field_42"]]
                    for c in range(20):
                        if (cmd2["field_510"] >> c) & 1:
                            m["field_227"][c] |= o["field_43"]


# ----------------------------------------------------------- job status
def _reset_markers(m: dict):
    """``method_1148``."""
    m["field_237"] = -1
    m["field_238"] = [-1] * 4
    m["field_239"] = [-1] * 4
    m["field_240"] = [-1] * 21


def innate_slots(ctx: Ctx, m: dict, clear_selection: bool):
    """``j.b(Lm;Z)V`` (new in the jar build; InitMemberAbilitySlot): the job's innate
    abilities (``field_250``) fill ``field_230``; each is replaced by a *learned* ability of
    the same group (ability ``field_40``) with a higher rank (``field_41``) whose flags
    (``field_47``) have bit2.  ``clear_selection`` also clears the 6 chosen abilities
    (``field_232``).  Then the menu markers are reset (``method_1148``)."""
    jr = ctx.jobs[m["field_176"]]
    m["field_229"] = 0
    for k in range(6):
        m["field_230"][k] = 0
        if clear_selection:
            m["field_232"][k] = 0
    for k in range(6):
        if jr["field_250"][k] > 0:
            m["field_230"][m["field_229"]] = jr["field_250"][k]
            m["field_229"] += 1
    ab = ctx.abilities
    for a in range(len(ab)):
        if ability_learned(ctx, m, a) and ab[a]["field_47"] & 4:
            for k in range(m["field_229"]):
                cur = ab[m["field_230"][k]]
                if ab[a]["field_40"] == cur["field_40"] and ab[a]["field_41"] > cur["field_41"]:
                    m["field_230"][k] = a
    _reset_markers(m)


def job_status(ctx: Ctx, m: dict, reset_abilities: bool):
    """``method_907`` (SetJobStatus) followed by :func:`equip_status`."""
    lv = level_for_exp(ctx, m["field_177"])
    m["field_200"] = lv
    job = m["field_176"]
    jr = ctx.jobs[job]
    jl = m["field_197"][job] if jr["field_255"] & 1 else 0
    m["field_231"] = jr["field_249"]
    for k in range(jl):
        if jr["field_252"][k] == 3 and jr["field_253"][k] == 1 and m["field_231"] < 6:
            m["field_231"] += 1
    if reset_abilities:
        innate_slots(ctx, m, True)
    hp, mp, st = ctx.level_row(lv, 0), ctx.level_row(lv, 1), ctx.level_row(lv, 2)
    f211, f210 = [0] * 7, [0] * 7
    for k in range(7):
        base = (hp if k == 0 else mp if k == 1 else st) << 8
        f211[k] = max(1, _cdiv(_s32(base * jr["field_248"][k]), 100))
        f210[k] = f211[k]
    for k in range(7):
        f211[k] = _s32(f211[k] + _cdiv(_s32(f211[k] * jl), 100) + (m["field_180"][k] << 8))
        f210[k] = _s32(f210[k] + (m["field_180"][k] << 8))
    f211[0] = _s32(f211[0] + (m["field_178"] << 8)); f210[0] = _s32(f210[0] + (m["field_178"] << 8))
    f211[1] = _s32(f211[1] + (m["field_179"] << 8)); f210[1] = _s32(f210[1] + (m["field_179"] << 8))
    for k in range(7):
        cap = 9999 if k == 0 else 999 if k == 1 else 99
        f211[k] = max(1, min(f211[k] >> 8, cap))
        f210[k] = max(1, min(f210[k] >> 8, cap))
    m["field_211"], m["field_210"] = f211, f210
    if reset_abilities:
        for j in range(20):
            jj = ctx.jobs[j] if j < len(ctx.jobs) else None
            if jj is None or not ctx.job_unlocked(j) or not (jj["field_255"] & 1):
                continue
            for k in range(m["field_197"][j]):
                v = jj["field_253"][k]
                kind = jj["field_252"][k]
                if kind == 1:
                    if not ability_learned(ctx, m, v) and v < 128:
                        m["field_184"][v // 8] = _s8(m["field_184"][v // 8] | 1 << (v % 8))
                elif kind == 2:
                    if not magic_learned(ctx, m, v) and v < 256:
                        m["field_183"][v // 8] = _s8(m["field_183"][v // 8] | 1 << (v % 8))
    equip_status(ctx, m)


# ---------------------------------------------------------- equipment
def equip_status(ctx: Ctx, m: dict):
    """``method_918`` (SetMemberEquipStatus): abilities, attribute bonuses,
    equipment, hand attack / hit, element / race / status words, clamps,
    castable-spell bits."""
    lvl1 = m["field_200"] + 1
    unarmed = True
    hands_active = 0
    jr = ctx.jobs[m["field_176"]]
    m["field_205"] = jr["field_246"]
    m["field_204"] = m["field_206"] = m["field_207"] = 0
    m["field_209"] = [0] * len(m.get("field_209") or [0] * 32)   # 32 in this build (25 in the research decompile)
    m["field_233"] = 0
    m["field_234"] = [0] * 128
    m["field_227"] = [0] * 20
    add_ability(ctx, m, 1)
    for k in range(m["field_229"]):
        add_ability(ctx, m, m["field_230"][k])
    for k in range(m["field_231"]):
        add_ability(ctx, m, m["field_232"][k])
    for s in range(5):
        if m["field_181"][s] != 0:
            add_ability(ctx, m, ctx.items[m["field_181"][s]]["field_261"])
    for a in range(len(ctx.abilities)):
        ab = ctx.abilities[a]
        if ab["field_47"] & 1 and ab["field_42"] > 0:
            cmd = ctx.commands[ab["field_42"]]
            for mg in range(len(ctx.magic)):
                if magic_learned(ctx, m, mg) and (cmd["field_510"] >> ctx.magic[mg]["field_150"]) & 1:
                    add_ability(ctx, m, a)
                    break
    add_ability(ctx, m, 2)
    m["field_236"] = [0] * 64
    m["field_235"] = 0
    for k in range(m["field_233"]):
        ab = ctx.abilities[m["field_234"][k]]
        if ab["field_42"] > 0:
            m["field_236"][m["field_235"]] = ab["field_42"]
            m["field_235"] += 1
    f211 = m["field_211"]
    if m["field_206"] & 8:                                  # Recollect: the Memory pool replaces attributes
        for k in range(5):
            f211[2 + k] = min(99, ctx.memory_pool[k])
    f212 = [0] * 13
    for k in range(7):
        f212[k] = f211[k]
    snap = f212[:7]
    ctx.scratch_995 = snap[:]
    for k in range(m["field_233"]):
        ab = ctx.abilities[m["field_234"][k]]
        for st in range(8):
            if (ab["field_37"] >> st) & 1:
                f212[st] = _s32(f212[st] + ab["field_38"])
                if ab["field_39"] != 0 and st >= 7:
                    # the jar indexes its 7-entry snapshot (j.field_995) with 7:
                    # ArrayIndexOutOfBoundsException (no retail ability does this)
                    raise IndexError("ability % bonus on stat 7 (original throws)")
                base = snap[st] if st < 7 else 0
                if ab["field_39"] > 0:
                    f212[st] = _s32(f212[st] + max(1, _cdiv(_s32(base * ab["field_39"]), 100)))
                elif ab["field_39"] != 0:
                    f212[st] = _s32(f212[st] + _cdiv(_s32(base * ab["field_39"]), 100))
    f212[7] = 0
    f213, f214, f215, f216, f217 = [0, 0], [0, 0], [0, 0], [0, 0], [0, 0]
    f219, f220 = [0, 0], [0, 0]
    f218 = list(m.get("field_218", [0, 0]))
    f212[9] = f212[10] = f212[11] = f212[12] = 0
    m["field_223"] = 0
    f221 = [0] * 5
    f222 = [0] * 3
    m["field_224"] = m["field_204"]
    m["field_225"] = 0
    eq = m["field_181"]
    for s in range(5):
        iid = eq[s]
        if iid == 0:
            continue
        it = ctx.items[iid]
        t = it["field_258"]
        if t in (0, 24, 25):
            pass
        elif 16 <= t <= 23:                                   # armour
            f212[9] = _s32(f212[9] + it["field_275"][0])
            f212[11] = _s32(f212[11] + it["field_275"][2])
            f212[10] = _s32(f212[10] + it["field_275"][1])
            f212[12] = _s32(f212[12] + it["field_275"][3])
            for e in range(1, 5):
                f221[e] |= it["field_270"][e]
            f222[2] |= it["field_273"]
            m["field_224"] = _s32(m["field_224"] | it["field_271"])
        else:                                                 # weapons (1..15) and anything else
            if s < 2:
                f213[s] = _s32(f213[s] + it["field_275"][0])
                f214[s] = _s32(f214[s] + it["field_275"][1])
                f215[s] |= it["field_270"][0]
                f216[s] |= it["field_273"]
                f217[s] |= it["field_271"]
                f218[s] = it["field_272"]
                f219[s] = iid
            unarmed = False
        if s < 2:
            f220[s] = t
        for k in range(5):
            f212[k + 2] = max(1, _s32(f212[k + 2] + it["field_275"][k + 4]))
            f212[k + 2] = min(99, f212[k + 2])                # per item (this build; not in the research decompile)
        m["field_225"] = _s32(m["field_225"] | it["field_274"])
        if it["field_275"][9] > 0:
            _modifier(m, it["field_275"][9], it["field_275"][10])
    hit_sum = 0
    for h in range(2):
        active = False
        this_id = eq[0] if h == 0 else eq[1]
        other_id = eq[1] if h == 0 else eq[0]
        if 0 < f220[h] <= 15:
            f213[h] = _s32(f213[h] + _cdiv(lvl1 + f212[2], 8) + 2)
            f214[h] = _s32(f214[h] + _cdiv(lvl1 + f212[3], 16))
            if (m["field_206"] & 4 and other_id != 0 and 0 < ctx.items[other_id]["field_258"] < 16
                    and ctx.items[this_id]["field_269"] & 4 and ctx.items[other_id]["field_269"] & 4):
                f213[h] = _cdiv(_s32(f213[h] * 3), 4)
            if m["field_206"] & 2 and other_id == 0 and ctx.items[this_id]["field_269"] & 2:
                f213[h] = _cdiv(_s32(f213[h] * 3), 2)
            active = True
        else:
            if not unarmed:
                f219[h] = -1
            if f219[h] >= 0 and h == m["field_175"]:
                f213[h] = _cdiv(lvl1 + f212[2], 8) + 2
                f214[h] = 80 + _cdiv(lvl1 + f212[3], 16)
                f220[h] = 0
                active = True
        f213[h] = max(0, f213[h])
        f214[h] = max(0, f214[h])
        if active:
            f212[7] = _s32(f212[7] + f213[h])
            hit_sum += f214[h]
            hands_active += 1
            f221[0] |= f215[h]
            f222[0] |= f216[h]
            m["field_223"] = _s32(m["field_223"] | f217[h])
    if hands_active > 1:
        hit_sum = _cdiv(hit_sum, hands_active)
    f212[7] = max(0, f212[7])
    f212[8] = max(0, hit_sum)
    for k in (9, 11, 10, 12):
        f212[k] = max(0, f212[k])
    for k in range(7):
        cap = 9999 if k == 0 else 999 if k == 1 else 99
        f212[k] = min(cap, f212[k])
    m["field_201"] = min(m["field_201"], f212[0])
    m["field_202"] = min(m["field_202"], f212[1])
    m.update(field_212=f212, field_213=f213, field_214=f214, field_215=f215, field_216=f216,
             field_217=f217, field_218=f218, field_219=f219, field_220=f220, field_221=f221, field_222=f222)
    m["field_228"] = [0] * 64
    m["field_226"] = [0] * 20
    for mg in range(len(ctx.magic)):
        rec = ctx.magic[mg]
        if magic_learned(ctx, m, mg) and (rec["field_151"] == 0 or
                                          (m["field_227"][rec["field_150"]] >> (rec["field_151"] - 1)) & 1):
            m["field_228"][mg // 8] = _s8(m["field_228"][mg // 8] | 1 << (mg % 8))
            m["field_226"][rec["field_150"]] += 1


# ------------------------------------------------------------- job points
def add_ap(ctx: Ctx, party: Sequence[int], members: Sequence[dict], slot: int, ap: int,
           max_level: int = 20) -> tuple:
    """``j.b(II)Z`` (class_20.method_926, AddAp): give ``ap`` job points to the member in
    party slot ``slot`` (0..5) and level its current job up while the points reach the
    next threshold (job ``field_251[level]``).

    Each level grants job entry ``(field_252, field_253)``: 1 ability (learned unless
    already known, then :func:`innate_slots` + :func:`job_status`), 2 magic (learned
    unless known), 3 a reported bonus.  The points are kept in an s16 and reset to 0 at
    the cap (level 20, the chapter cap ``max_level`` = ``j.field_985``, or the member's
    cap ``field_198``).  Returns (any level gained, [(kind, id) reported]).
    """
    if not 0 <= slot <= 5:
        return False, []
    mid = party[slot]
    if mid == -1:
        return False, []
    m = members[mid]
    j = m["field_176"]
    jr = ctx.jobs[j]
    if jr["field_255"] & 1 == 0:
        return False, []
    if jr["field_251"][m["field_197"][j]] <= 0:
        return False, []
    s16 = lambda v: ((v + 0x8000) & 0xFFFF) - 0x8000          # noqa: E731
    m["field_199"][j] = s16(m["field_199"][j] + ap)
    gained, report = False, []
    while True:
        lv = m["field_197"][j]
        if lv >= 20 or lv >= max_level or lv >= m["field_198"][j]:
            m["field_199"][j] = 0
            break
        if jr["field_251"][lv] > m["field_199"][j]:
            break
        kind, ident = jr["field_252"][lv], jr["field_253"][lv]
        if kind == 1:
            if not ability_learned(ctx, m, ident):
                report.append((1, ident))
                if ident < 128:
                    m["field_184"][ident // 8] = _s8(m["field_184"][ident // 8] | 1 << (ident % 8))
                    innate_slots(ctx, m, False)
                    job_status(ctx, m, False)
        elif kind == 2:
            if not magic_learned(ctx, m, ident):
                report.append((2, ident))
                if ident < 256:
                    m["field_183"][ident // 8] = _s8(m["field_183"][ident // 8] | 1 << (ident % 8))
        elif kind == 3:
            report.append((3, ident))
        m["field_197"][j] = _s8(m["field_197"][j] + 1)
        m["field_199"][j] = s16(m["field_199"][j] - jr["field_251"][lv])
        gained = True
        job_status(ctx, m, False)
    return gained, report
