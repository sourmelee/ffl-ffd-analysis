"""Battle command menu, Memorandom and the Recollect "Memory" pool.

Reference models of the original Android routines (``libjniproxy.so``), checked
byte-for-byte by ``tools/command_oracle.py`` (cases ``btlability``, ``abiluse``,
``menucmd``, ``selcmd``, ``mklist``, ``mlearn``, ``alearn``, ``memory``, ``memedit``,
``partymem``).  Spec: ``docs/formats/battle_resolution.md`` §10 (commands,
Memorandom, Recollect).

The GameClass-level state these routines read (members, ability / command /
item / magic tables, inventory, shared learned bits, the Memory pool) lives in
:class:`GameState`; BattleClass menu fields in :class:`MenuState`.
"""

from __future__ import annotations

from .actor import ByteStruct, Btlact, Item, Magic, Member, Rng
from .cint import s32

ABILITY_SIZE = 0x30
COMMAND_SIZE = 0x30

#: Commands every party member always has (SetMemberCommandAbility tail).
ITEM, DEFEND, CHANGE = 2, 3, 4

#: GameClass::SetMemory clamp.
MEMORY_MIN, MEMORY_MAX = 10, 0xff
#: Memory stat index -> MEMBER_STATUS base-stat offset overwritten under Recollect.
MEMORY_STATS = ('str', 'spd', 'vit', 'int', 'mnd')


class Ability(ByteStruct):
    """PASSIVEABILITY_DATA (0x30 B at ``*(GameClass+0x34410) + id*0x30``)."""
    SIZE = ABILITY_SIZE
    FIELDS = {
        'cost': (0x10, 'u8'), 'stat_mask': (0x11, 'u8'), 'stat_flat': (0x12, 'u8'),
        'stat_pct': (0x13, 'u8'), 'category': (0x14, 'u8'), 'priority': (0x15, 'u8'),
        'command': (0x16, 'u8'), 'rank': (0x18, 'i16'), 'equip_types': (0x1c, 'u32'),
        'flags124': (0x20, 'u16'), 'flags12c': (0x22, 'u16'), 'flags130': (0x24, 'u8'),
    }

    @classmethod
    def from_def(cls, d):
        """From :class:`ffd.jobs.progression.AbilityDef` (LoadPassiveAbility map)."""
        a = cls()
        for off, v in ((0x10, d.cost), (0x11, d.stat_mask), (0x12, d.stat_flat),
                       (0x13, d.stat_pct), (0x14, d.category), (0x15, d.priority),
                       (0x16, d.command), (0x24, d.flags130), (0x25, d.mod1[0]),
                       (0x27, d.mod1[1]), (0x26, d.mod2[0]), (0x28, d.mod2[1]),
                       (0x29, d.sort_group), (0x2a, d.sort_flags)):
            a.b[off] = v & 0xFF
        a.put(0x18, d.rank, 'i16')
        a.put(0x1c, d.equip_types, 'u32')
        a.put(0x20, d.flags124, 'u16')
        a.put(0x22, d.flags12c, 'u16')
        return a


class Command(ByteStruct):
    """COMMANDABILITY_DATA (0x30 B at ``*(GameClass+0x343e8) + id*0x30``).

    ``menu_mode`` (+0x1e, body[11..12]) bits used here: 0 opens a sub-list,
    2 three columns (else two), 8/10/11/12 item filters (MakeListToCommand),
    13 spells gated by the castable bitmap (member +0x2b4).  ``flags`` (+0x24,
    body[17..18]): bit5 two target passes, **bit10 Memorandom**, bit11 blocked at
    3 Focus charges.
    """
    SIZE = COMMAND_SIZE
    FIELDS = {
        'w10': (0x10, 'u16'), 'b12': (0x12, 'u8'), 'w14': (0x14, 'u16'), 'b16': (0x16, 'u8'),
        'status_block': (0x18, 'i16'), 'weapon_types': (0x1a, 'i16'),
        'target_class': (0x1c, 'u8'), 'menu_mode': (0x1e, 'u16'),
        'category_mask': (0x20, 'u32'), 'flags': (0x24, 'u16'), 'default_action': (0x26, 'u8'),
        'script': (0x28, 'u16'), 'side_mask': (0x2a, 'u8'), 'menu_sort': (0x2b, 'u8'),
        'menu_flags': (0x2c, 'u8'),
    }

    @classmethod
    def from_def(cls, c):
        """From :class:`ffd.jobs.progression.CommandDef` (LoadCommandAbility map)."""
        k = cls()
        k.put(0x10, c.w10, 'u16'); k.b[0x12] = c.b12; k.put(0x14, c.w14, 'u16')
        k.b[0x16] = c.b16; k.put(0x18, c.status_block, 'u16')
        k.put(0x1a, c.weapon_types, 'u16'); k.b[0x1c] = c.target_class
        k.put(0x1e, c.w1e, 'u16'); k.put(0x20, c.category_mask, 'u32')
        k.put(0x24, c.flags24, 'u16'); k.b[0x26] = c.default_action
        k.put(0x28, c.action_script, 'u16'); k.b[0x2a] = c.side_mask
        k.b[0x2b] = c.menu_sort; k.b[0x2c] = c.menu_flags
        return k


class MenuState(ByteStruct):
    """BattleClass battle-menu fields ``BC+0x6e00 .. BC+0x7000`` (offsets below are
    relative to 0x6e00)."""
    BASE = 0x6e00
    SIZE = 0x200
    FIELDS = {
        'open': (0x0d, 'u8'),            # BC+0x6e0d menu open
        'command': (0x28, 'i32'),        # BC+0x6e28 selected command id
        'list_count': (0x80, 'i32'),     # BC+0x6e80 command-menu entries
    }
    LIST = 0x84                          # BC+0x6e84 int[] command ids shown
    ENABLE = 0x184                       # BC+0x6f84 u8[64] selectable, indexed by command id


class GameState:
    """GameClass tables and fields the command / Memory routines read or write."""

    def __init__(self, rng=None):
        self.rng = rng or Rng()
        self.members = {}                # idx -> Member   (GC+0x1a180 + idx*0x4c4)
        self.member_count = 0            # GC+0x1a17c (UpdateMemoryParam loop)
        self.abilities = {}              # id -> Ability   (*(GC+0x34410))
        self.ability_count = 0           # GC+0x34408
        self.commands = {}               # id -> Command   (*(GC+0x343e8))
        self.items = {}                  # id -> Item      (GC+0x25380)
        self.magic = {}                  # id -> Magic     (*(GC+0x343c0))
        self.magic_count = 0             # GC+0x343e0
        self.inventory = [0] * 640       # *(GC+0x25340): item id per bag slot
        self.counts = {}                 # *(GC+0x25338): item id -> quantity
        self.bag_side = 0                # GC+0x21730 (Light 0 / Dark 1)
        self.bag_abilities = {}          # side -> 16 B learned-ability bits (GC+0x214f4)
        self.bag_magic = {}              # side -> 32 B learned-magic bits  (GC+0x21494)
        self.magic_links = []            # boot §10 (*(GC+0x4de68)): (spell, learned-if spell)
        self.memory = [MEMORY_MIN] * 5   # GC+0x4deb4: Recollect STR, SPD, VIT, INT, MND
        self.pool_count = 0              # GC+0x21528
        self.pool = [0] * 128            # GC+0x2152c: select-list ability ids (-1 = taken)
        self.list = []                   # GC+0x17654 count / +0x1766c ids (command sub-list)
        self.hooks = []

    def rand(self, n):
        return self.rng.rand(n)

    def hook(self, name, *args):
        self.hooks.append((name,) + args)

    def ability(self, aid) -> Ability:
        return self.abilities.get(aid) or Ability()

    def command(self, cid) -> Command:
        return self.commands.get(cid) or Command()

    def item(self, iid):
        """GetItemData: NULL (and an error log line) outside 0..0x27f."""
        if not 0 <= iid < 0x280:
            self.hook('GameClass::_sprintf')
            return None
        return self.items.get(iid) or Item()

    def mgc(self, mid) -> Magic:
        return self.magic.get(mid) or Magic()

    def member_of(self, idx) -> Member:
        return self.members.setdefault(idx, Member())


def _bit(buf, i) -> int:
    return (buf[i >> 3] >> (i & 7)) & 1 if 0 <= (i >> 3) < len(buf) else 0


# --------------------------------------------------------------- learning ---

def is_ability_learn(gs: GameState, idx: int, aid: int) -> bool:
    """GameClass::IsAbilityLearn(member index, id): shared bag bit or the
    member's own bit (+0x9c); ids > 127 are never learned."""
    if aid > 0x7f:
        return False
    return bool(_bit(gs.bag_abilities.get(gs.bag_side, bytes(16)), aid)
                or _bit(gs.member_of(idx).b[0x9c:0xac], aid))


def is_magic_learn(gs: GameState, m: Member, spell: int) -> bool:
    """GameClass::IsMagicLearn(MEMBER_STATUS&, int) fx:138679.

    Shared bag bit or member +0x5c bit; otherwise a spell of category 1..13 is
    also known when a boot §10 link (spell, other) exists and ``other`` is known
    (retail: the ten Spellblade techniques follow Fire, Blizzard, Thunder, Poison,
    Silence, Sleep, Drain, Osmose, Cure, Break)."""
    if spell >= 0x100:
        return False
    if _bit(gs.bag_magic.get(gs.bag_side, bytes(32)), spell) or _bit(m.b[0x5c:0x7c], spell):
        return True
    if (gs.mgc(spell).category - 1) & 0xFF < 0xd:
        for a, b in gs.magic_links:
            if a == spell and is_magic_learn(gs, m, b):
                return True
    return False


def create_member_select_ability_list(gs: GameState, m: Member, commands_only: bool) -> int:
    """GameClass::CreateMemberSelectAbilityList fx:139277 (also ARM-checked by
    tools/job_oracle.py): learned, not hidden (flags130 & 0xc), one entry per
    category (a higher priority replaces a lower one in place); with
    ``commands_only`` only abilities that grant a command are appended."""
    owner = gs.member_of(m.get(0x30, 'i8'))
    pool = []
    for u in range(3, gs.ability_count):
        if u >= 0x80:
            continue
        d = gs.ability(u)
        if not (_bit(gs.bag_abilities.get(gs.bag_side, bytes(16)), u) or _bit(owner.b[0x9c:0xac], u)):
            continue
        if d.flags130 & 0xc:
            continue
        if d.category:
            hit = next((i for i, v in enumerate(pool) if v == u or (
                d.category == gs.ability(v).category and gs.ability(v).priority < d.priority)), None)
            if hit is not None:
                pool[hit] = u
                continue
        if not commands_only or d.command:
            pool.append(u)
    gs.pool_count = len(pool)
    gs.pool = pool + [0] * (128 - len(pool))
    return len(pool)


# ------------------------------------------------------------ command menu ---

def set_btl_player_ability(gs: GameState, a: Btlact) -> None:
    """BattleClass::SetBtlPlayerAbility fx:68278 — the actor's command menu.

    Normal: the member's command list (+0x412/+0x414, ids 1..63) with
    ``enabled = member +0xac bit (slot & 31) clear``.  Memorandom (act bit30):
    on first entry (act bit29 clear) up to four *distinct* random abilities from
    ``CreateMemberSelectAbilityList(member, commands_only=True)`` — each draw
    ``Rand(pool size)`` repeated while it hits an already-taken slot — are
    stored at +0x3f4/+0x3f8 and act bit29 is set; later entries reuse them.
    The menu is then the picks' commands (all enabled) + Defend + Change (no
    Item); the count +0x2b0 excludes Defend/Change (the menu itself stops at
    the -1 terminator)."""
    idx = a.i32(0x10)
    if idx < 0:
        return
    for o in range(0x2b4, 0x3b4, 4):
        a.set32(o, 0xffffffff)
    a.b[0x3b4:0x3f4] = bytes(0x40)
    m = gs.member_of(idx)
    act = a.u32(0xc0)
    if not (act >> 30) & 1:
        a.set32(0x2b0, 0)
        n = m.get(0x412, 'i16')
        cnt = 0
        for i in range(max(0, n)):
            v = m.get(0x414 + 2 * i, 'i16')
            if v != 0 and v < 0x40:
                a.set32(0x2b4 + 4 * cnt, v)
                cnt = a.i32(0x2b0) + 1
                a.set32(0x2b0, cnt)
                a.b[0x3b4 + v] = int(((m.u32(0xac) >> (i & 0x1f)) & 1) == 0)
        return
    if not (act >> 29) & 1:
        create_member_select_ability_list(gs, m, True)
        a.set32(0x3f4, 0)
        for o in range(0x3f8, 0x408, 4):
            a.set32(o, 0xffffffff)
        pool = gs.pool
        for k in range(min(gs.pool_count, 4)):
            while True:
                i = gs.rand(gs.pool_count)
                aid = pool[i]
                if aid >= 1:
                    break
            cmd = gs.ability(aid).command
            n = a.i32(0x3f4)
            a.set32(0x3f8 + 4 * k, aid)
            a.set32(0x3f4, n + 1)
            a.set32(0x2b4 + 4 * n, cmd)
            a.b[0x3b4 + cmd] = 1
            pool[i] = -1
        a.set32(0xc0, a.u32(0xc0) | 0x20000000)
    else:
        k = 0
        while k < a.i32(0x3f4):
            cmd = gs.ability(a.i32(0x3f8 + 4 * k)).command
            a.set32(0x2b4 + 4 * k, cmd)
            a.b[0x3b4 + cmd] = 1
            k += 1
    n = a.i32(0x3f4)
    a.set32(0x2b4 + 4 * n, DEFEND)
    a.b[0x3b7] = a.b[0x3b8] = 1
    a.set32(0x2b8 + 4 * n, CHANGE)
    a.set32(0x2b0, n)


def is_ability_use(gs: GameState, a: Btlact, cid: int) -> bool:
    """BattleClass::IsAbilityUse fx:68418: not blocked by the actor's status
    (``+0xb4 & status_block``), not a flags-bit11 command at >= 3 Focus charges
    (state bit19, +0x1fc), and — when the command names weapon types — a hand
    item of one of those types."""
    c = gs.command(cid)
    if a.u32(0xb4) & s32(c.status_block):
        return False
    if (c.flags >> 11) & 1 and (a.u32(0xb8) >> 19) & 1 and a.i32(0x1fc) >= 3:
        return False
    wt = c.weapon_types
    if wt != 0:
        mask = 0
        for off in (0x164, 0x168):
            iid = a.i32(off)
            if iid >= 1:
                it = gs.item(iid)
                if it is not None:
                    mask |= 1 << (it.type & 0x1f)
        if not (mask & s32(wt)):
            return False
    return True


def check_battle_menu_command(gs: GameState, menu: MenuState, a: Btlact) -> None:
    """BattleClass::CheckBattleMenuCommand fx:72922 (list part; the widget part
    runs only while the menu widget exists): copy the actor's -1-terminated
    command list; a command is selectable when its enabled byte is set (or state
    bit17) and IsAbilityUse passes; Defend (3) and Change (4) always are."""
    menu.set32(0x80, 0)
    menu.b[0x184:0x1c4] = bytes(0x40)
    off = 0x2b4
    cmd = a.i32(off)
    n = 0
    while cmd >= 0:
        menu.set32(MenuState.LIST + 4 * n, cmd)
        if a.b[0x3b4 + cmd] or (a.u32(0xb8) >> 17) & 1:
            menu.b[MenuState.ENABLE + cmd] = int(is_ability_use(gs, a, cmd))
        n = menu.i32(0x80) + 1
        menu.set32(0x80, n)
        off += 4
        cmd = a.i32(off)
    menu.b[0x187] = menu.b[0x188] = 1


def start_select_command(gs: GameState, menu: MenuState, a: Btlact) -> None:
    """BattleClass::StartSelectCommand fx:74036 — what choosing a command does.

    A command with flags bit10 (retail: only 34 *Memorandom*) sets act bit30,
    clears bit29 and re-opens the command menu for the same actor
    (StartBattleMenu -> SetBtlPlayerAbility rolls the picks).  Otherwise a
    sub-list command (menu_mode bit0) opens its list, a command with a target
    class opens target selection, anything else ends the menu."""
    c = gs.command(menu.i32(0x28))
    a.b[0x48c + a.i32(0x478)] = 0
    if (c.flags >> 10) & 1:
        a.set32(0xc0, (a.u32(0xc0) & 0x9fffffff) | 0x40000000)
        gs.hook('StartBattleMenu')
    elif c.menu_mode & 1:
        gs.hook('StartBattleMenuSkill', 1, 0)
    elif c.target_class:
        gs.hook('StartSelectTarget', c.target_class)
    else:
        gs.hook('EndBattleMenu', 1)


def make_list_to_command(gs: GameState, m: Member, cid: int, include_unknown: bool,
                         memorandom: bool) -> int:
    """GameClass::MakeListToCommand fx:136993 — the sub-list of a command.

    For each category bit c of the command's ``category_mask`` (0..19):
    c = 0 lists bag items that pass the command's item filter; c >= 1 lists the
    category's spells in table order: known ones (IsMagicLearn of the member
    named by member +0x30) — and only when not ``memorandom`` and menu_mode
    bit13, the castable bit (member +0x2b4) is also required — unknown ones as a
    0 placeholder unless menu_flags bit3; trailing placeholders are dropped and
    the list is padded with 0 to a multiple of the column count after every
    spell category.  Returns the count (GC+0x17654)."""
    out = gs.list = []
    if cid == 0:
        return 0
    c = gs.command(cid)
    mode = c.menu_mode
    cols = 3 if mode & 4 else 2
    keep = 0                                            # count after the last real entry
    owner = gs.member_of(m.get(0x30, 'i8'))
    for cat in range(20):
        if not (c.category_mask >> cat) & 1:
            continue
        if cat == 0:
            for iid in gs.inventory:
                if iid == 0 or gs.counts.get(iid, 0) < 1:
                    continue
                it = gs.items.get(iid) or Item()
                uf = it.get(0x20, 'u16')
                u = 0
                if (mode >> 8) & 1 and (uf >> 2) & 1:
                    u = int(it.type == 0 or it.type >= 0x18)
                if (mode >> 10) & 1:
                    u |= (uf >> 6) & 1
                if (mode >> 11) & 1:
                    u |= (uf >> 7) & 1
                ok = (u or (uf >> 8) & 1) if (mode >> 12) & 1 else u
                if ok:
                    out.append(iid)
            continue
        for sid in range(gs.magic_count):
            if gs.mgc(sid).category != cat:
                continue
            if is_magic_learn(gs, owner, sid) or include_unknown:
                if memorandom or not (mode >> 13) & 1 or _bit(m.b[0x2b4:0x2f4], sid):
                    out.append(sid)
                    keep = max(len(out), keep)
            elif not (c.menu_flags >> 3) & 1:
                out.append(0)
        del out[keep:]
        while len(out) % cols:
            out.append(0)
        keep = len(out)
    return len(out)


def parse_magic_links(boot: bytes):
    """boot_data.dat section 10 (TOC +0x28..+0x2c, kept at ``*(GameClass+0x4de68)``):
    BE u16 count, then (spell, prerequisite) BE u16 pairs read by IsMagicLearn."""
    import struct
    start, end = struct.unpack_from('<ii', boot, 0x28)
    blob = boot[start:end]
    n = struct.unpack_from('>H', blob, 0)[0]
    return [struct.unpack_from('>HH', blob, 2 + 4 * i) for i in range(n)]


# ---------------------------------------------------------------- Memory ---

def get_memory(gs: GameState, k: int) -> int:
    """GameClass::GetMemory (event reference type 7 reads this too)."""
    return gs.memory[k]


def check_memory(gs: GameState, k: int) -> bool:
    """GameClass::CheckMemory: the stat can still grow (< 255)."""
    return gs.memory[k] < MEMORY_MAX


def set_memory(gs: GameState, k: int, delta: int) -> int:
    """GameClass::SetMemory: ``clamp(value + delta, 10, 255)``; returns 1."""
    gs.memory[k] = max(min(s32(gs.memory[k] + delta), MEMORY_MAX), MEMORY_MIN)
    return 1


def update_memory_param(gs: GameState, menu_cursor: int, deltas, used: int) -> None:
    """MenuClass::UpdateMemoryParam fx:161446 — confirming the Memory screen.

    Consumes ``used`` of the item in bag slot ``menu_cursor`` (MenuClass +0x28,
    +0x884), adds each pending delta (MenuClass +0x870..+0x880) to a stat that
    is still below 255, then recomputes every member (SetMemberEquipStatus)."""
    gs.hook('GameClass::AddItem', gs.inventory[menu_cursor], -used)
    for k in range(5):
        if check_memory(gs, k):
            set_memory(gs, k, deltas[k])
    for i in range(gs.member_count):
        gs.hook('GameClass::SetMemberEquipStatus', i)


def set_party_memory_param(gs: GameState, k: int, value: int, absolute: bool) -> None:
    """FieldClass::SetPartyMemoryParam fx:127434 (event op 0x7b): add ``value``,
    or set the stat to ``value`` when ``absolute``; recompute members 0..7."""
    cur = get_memory(gs, k) if absolute else 0
    set_memory(gs, k, value - cur)
    for i in range(8):
        gs.hook('GameClass::SetMemberEquipStatus', i)


def memory_edit_step(gs: GameState, pending, used: int, k: int, up: bool, points: int,
                     owned: int):
    """One +/- press on the Memory screen (MenuClass::ItemFunc case 6, fx:158434 —
    MEDIUM, decompile only).  Returns the new (pending, used) or None when the
    press is refused.  A press moves ``points`` (the item's struct +0x38) into or
    out of stat ``k``; the pending total may not drop below the current value,
    one more item must be owned, and the total may overshoot 255 by at most
    ``points - 1`` (SetMemory clamps at confirmation)."""
    step = 1 if up else -1
    delta = step * points
    total = delta + pending[k] + gs.memory[k]
    if gs.memory[k] <= total and used + step <= owned and total - 0xff < points:
        pending = list(pending)
        pending[k] += delta
        return pending, used + step
    return None
