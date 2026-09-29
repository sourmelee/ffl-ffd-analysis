"""Battle structures as byte images: ``BTLACT``, ``MEMBER_STATUS`` (battle subset),
item / magic / monster structs, and the ``BattleClass`` fields the resolution
code reads.

The models in :mod:`ffd.battle` operate on these byte images so they can be
checked byte-for-byte against the original ARM64 code
(``tools/battle_oracle.py``).  Every named field below carries the evidence that
fixed its meaning; see ``docs/formats/battle_resolution.md`` §2 for the prose.

Confidence legend (per field):
    HIGH   write *and* read chain traced + oracle-verified (loader probe or
           differential fuzz of the consuming routine)
    MED    decompile-only, consistent across several routines
    LOW    single observation / name by analogy
"""

from __future__ import annotations

import struct

from .cint import s32

BTLACT_SIZE = 0x840
MEMBER_SIZE = 0x4c4
ITEM_SIZE = 0x60
MAGIC_SIZE = 0x58
MONSTER_SIZE = 0x50

_FMT = {'u8': '<B', 'i8': '<b', 'u16': '<H', 'i16': '<h', 'u32': '<I', 'i32': '<i'}


class ByteStruct:
    """A fixed-size little-endian byte image with named fields."""

    SIZE = 0
    FIELDS: dict = {}          # name -> (offset, kind)

    def __init__(self, data=None):
        object.__setattr__(self, 'b', bytearray(data if data is not None else self.SIZE))
        if len(self.b) < self.SIZE:
            self.b.extend(bytes(self.SIZE - len(self.b)))

    # raw access ---------------------------------------------------------
    def get(self, off, kind='i32'):
        return struct.unpack_from(_FMT[kind], self.b, off)[0]

    def put(self, off, v, kind='i32'):
        f = _FMT[kind]
        size = struct.calcsize(f)
        struct.pack_into('<' + {1: 'B', 2: 'H', 4: 'I'}[size], self.b, off,
                         v & ((1 << (8 * size)) - 1))

    def i32(self, off):
        return struct.unpack_from('<i', self.b, off)[0]

    def u32(self, off):
        return struct.unpack_from('<I', self.b, off)[0]

    def set32(self, off, v):
        struct.pack_into('<I', self.b, off, v & 0xFFFFFFFF)

    def or32(self, off, mask):
        self.set32(off, self.u32(off) | mask)

    def u8(self, off):
        return self.b[off]

    def bytes(self):
        return bytes(self.b)

    # named access -------------------------------------------------------
    def __getattr__(self, name):
        try:
            off, kind = type(self).FIELDS[name]
        except KeyError:
            raise AttributeError(name) from None
        return self.get(off, kind)

    def __setattr__(self, name, value):
        if name in type(self).FIELDS:
            off, kind = type(self).FIELDS[name]
            self.put(off, value, kind)
        else:
            object.__setattr__(self, name, value)

    def copy(self):
        c = type(self)(self.b)
        for k, v in self.__dict__.items():
            if k != 'b':
                object.__setattr__(c, k, v)
        return c


# ---------------------------------------------------------------------------
# BTLACT (0x840 bytes, BattleClass + 0x1a8 + slot*0x840; slots 0-4 party,
# 5-12 enemies)
# ---------------------------------------------------------------------------
#: name -> (offset, kind, confidence, evidence)
BTLACT_CATALOG = [
    ('present',          0x000, 'u8',  'HIGH', 'SetBtlEnemyParam writes 1; every routine tests *a != 0'),
    ('party_slot',       0x004, 'i32', 'MED',  'IsBothHand(slot) in CheckClitical; hit-list identity in SetNormalPhysicAttack'),
    ('member_id',        0x010, 'i32', 'HIGH', 'CheckEquipFlag indexes MEMBER_STATUS by it; enemy: monster id'),
    ('side',             0x014, 'i32', 'HIGH', '0 party, 1 enemy (SetBtlEnemyParam writes 1)'),
    ('monster_id',       0x018, 'i32', 'HIGH', 'SetBtlEnemyParam'),
    ('level',            0x028, 'i32', 'HIGH', 'member +0x114 + 1 / monster body[0]'),
    ('max_hp',           0x02c, 'i32', 'HIGH', ''),
    ('hp',               0x030, 'i32', 'HIGH', ''),
    ('max_mp',           0x034, 'i32', 'HIGH', 'enemy: HP/8'),
    ('mp',               0x038, 'i32', 'HIGH', ''),
    ('str',              0x03c, 'i32', 'HIGH', 'member +0x1f8 (adj); enemy: level'),
    ('vit',              0x040, 'i32', 'HIGH', 'member +0x200 (adj); enemy: level; physical damage taken x(256-VIT)/256'),
    ('int',              0x044, 'i32', 'HIGH', 'member +0x204 (adj); enemy body[26]'),
    ('mnd',              0x048, 'i32', 'HIGH', 'member +0x208 (adj); enemy body[26]'),
    ('weapon_atk',       0x04c, 'i32', 'HIGH', 'member +0x20c; enemy body[15]; physical base = W<<6'),
    ('enemy_power',      0x050, 'i32', 'HIGH', 'enemy body[16]; physical power = v<<6'),
    ('hit',              0x054, 'i32', 'HIGH', 'member +0x210 (weapon acc + (SPD+Lv)/16); enemy body[17]'),
    ('defense',          0x058, 'i32', 'HIGH', 'member +0x214 (armor body[32]); enemy body[18]'),
    ('evade',            0x05c, 'i32', 'HIGH', 'member +0x218 (armor body[33]); enemy body[19]; IsPhysicAttackHit'),
    ('mdef',             0x060, 'i32', 'HIGH', 'member +0x21c (armor body[34]); enemy body[20]; CalcMagicDmg (255-MDEF)/255'),
    ('mevade',           0x064, 'i32', 'HIGH', 'member +0x220 (armor body[35]); enemy body[21]; IsMagicHit'),
    ('spd',              0x068, 'i32', 'HIGH', 'member +0x1fc (adj); enemy body[24]+Rand(body[25]-body[24]+1)'),
    ('atk_element',      0x06c, 'i32', 'HIGH', 'member +0x244 (weapon body[21]); enemy 0'),
    ('elem_weak',        0x070, 'i32', 'HIGH', 'x1.5 (CalcElementPoint); enemy body[29]; armor body[21]'),
    ('elem_half',        0x074, 'i32', 'HIGH', 'x1/2; enemy body[30]; armor body[22]'),
    ('elem_null',        0x078, 'i32', 'HIGH', 'x0; enemy body[31]; armor body[23]'),
    ('elem_absorb',      0x07c, 'i32', 'HIGH', 'negated; enemy body[32]; armor body[24]'),
    ('race_killer',      0x080, 'i32', 'HIGH', 'attacker race mask; member +0x24e; enemy body[28]'),
    ('race',             0x084, 'i32', 'HIGH', 'target race membership (x1.5); enemy body[28]; bit7 = undead (heal/drain swap)'),
    ('race_resist',      0x088, 'i32', 'HIGH', 'target race resist (halves race point); enemy 0'),
    ('add_status',       0x08c, 'i32', 'HIGH', 'weapon on-hit status mask; enemy body[33..34]'),
    ('add_status_rate',  0x090, 'i32', 'HIGH', 'Rand(99) < rate; enemy body[35]'),
    ('status_immune',    0x094, 'i32', 'HIGH', 'blocks status word bits; enemy body[36..37]'),
    ('timed_immune',     0x098, 'i32', 'HIGH', 'blocks timed-status bits (SetMagicStatus); party 0; enemy body[38..41]'),
    ('auto_timed',       0x09c, 'i32', 'HIGH', 'timed statuses applied at battle start; enemy body[42..45]'),
    ('row',              0x0a0, 'i32', 'MED',  '1 = back row (halves physical, IsAtkRangeBack)'),
    ('enemy_flags',      0x0a4, 'i32', 'HIGH', 'boss class, enemy body[27] & 6: bit1 mini-boss, bit2 boss (boss death action); act-bit13 attacks and spells without target flag bit3 miss'),
    ('dmg_rate',         0x0a8, 'i32', 'HIGH', 'final % on every damage this actor deals (CalcRevisionDmg)'),
    ('elem_override',    0x0ac, 'i32', 'MED',  'action element override'),
    ('race_override',    0x0b0, 'i32', 'MED',  'action race-killer override'),
    ('status',           0x0b4, 'u32', 'HIGH', 'status word (see STATUS_BITS)'),
    ('state',            0x0b8, 'u32', 'HIGH', 'timed-status / transient state word (see STATE_BITS)'),
    ('result',           0x0bc, 'u32', 'MED',  'per-action result / display flags'),
    ('act',              0x0c0, 'u32', 'MED',  'current action flags (see ACT_BITS)'),
    ('act2',             0x0c4, 'u32', 'MED',  'statuses this actor inflicted this action'),
    ('hp_delta',         0x0c8, 'i32', 'HIGH', 'pending HP change (negative = damage)'),
    ('hp_delta_commit',  0x0cc, 'i32', 'HIGH', 'committed by DamageActionExec, applied by ReflectionDamageOne'),
    ('mp_delta',         0x0d0, 'i32', 'HIGH', 'pending MP change'),
    ('mp_delta_commit',  0x0d4, 'i32', 'HIGH', ''),
    ('status_remove',    0x0d8, 'u32', 'HIGH', 'pending status removal mask'),
    ('status_remove_commit', 0x0dc, 'u32', 'HIGH', 'ClsStatus input'),
    ('status_add',       0x0e0, 'u32', 'HIGH', 'pending status add mask'),
    ('status_add_commit', 0x0e4, 'u32', 'HIGH', 'AddStatus input'),
    ('timed_add',        0x0e8, 'u32', 'HIGH', 'pending timed-status mask (SetMagicDamage)'),
    ('speed_factor',     0x138, 'i32', 'HIGH', '16 normal, 24 Haste, 8 Slow; ATB step per scheduler pass'),
    ('next_turn_pct',    0x13c, 'i32', 'HIGH', 'ATB threshold % for the next turn (x magic +0x1e/100), back to 100'),
    ('atk_factor',       0x140, 'i32', 'HIGH', '32 normal, 40 attack-up, 24 attack-down; dmg*f>>5'),
    ('phys_taken',       0x144, 'i32', 'HIGH', '32 normal, 24 Protect, 40 defence-down; dmg*f>>5'),
    ('phys_taken_pct',   0x148, 'i32', 'HIGH', 'enemy body[22]; % of physical damage taken'),
    ('mag_taken',        0x14c, 'i32', 'HIGH', '32 normal, 24 Shell, 40 magic-defence-down; dmg*f/32'),
    ('mag_taken_pct',    0x150, 'i32', 'HIGH', 'enemy body[23]; % of magic damage taken'),
    ('fixed_dmg_on',     0x154, 'u8',  'MED',  'CalcPhysicAttackDmg returns fixed_dmg'),
    ('fixed_dmg',        0x158, 'i32', 'MED',  ''),
    ('dual_armed',       0x15c, 'u8',  'HIGH', 'SetBtlEquipParam: both hands hold weapons'),
    ('hand_mode',        0x160, 'i32', 'MED',  'SetBtlEquipParam'),
    ('hand0_item',       0x164, 'i32', 'HIGH', ''),
    ('hand1_item',       0x168, 'i32', 'HIGH', ''),
    ('hand0_type',       0x16c, 'i32', 'HIGH', ''),
    ('hand1_type',       0x170, 'i32', 'HIGH', ''),
    ('hand_in_use',      0x174, 'i32', 'MED',  '-1 = both / not a per-hand swing'),
    ('weapon_in_use',    0x17c, 'i32', 'MED',  'SetUseWeaponParam'),
    ('hit_flags',        0x1a4, 'u32', 'MED',  'display: 1 hit, 0x40 ..., 0x80 by party, 0x100 by enemy'),
    ('hit_element',      0x1a8, 'i32', 'MED',  'element shown for the hit'),
    ('turn_count',       0x19c, 'i32', 'HIGH', 'BSC param 0; +1 when a queued player command starts (BattleScaduleMain)'),
    ('stop_timer',       0x1b0, 'i32', 'HIGH', 'Stop: -1 per scheduler pass (CheckMagicStatusInterval)'),
    ('speed_timer',      0x1b4, 'i32', 'HIGH', 'Haste/Slow: -1 per pass, then speed factor 16'),
    ('paralysis_timer',  0x1c4, 'i32', 'HIGH', '-speed factor per pass; recovery roll at 0 (CheckChrStatusInterval)'),
    ('regen_timer',      0x1c8, 'i32', 'HIGH', '-2 per pass; tick (maxHP/64) when it was < 2, reload time_unit'),
    ('regen_ticks',      0x1cc, 'i32', 'HIGH', 'regen ticks left'),
    ('sap_timer',        0x1d0, 'i32', 'HIGH', '-16 per pass; tick (-maxHP/128 HP) at 0, reload 16*time_unit/6'),
    ('sap_ticks',        0x1d4, 'i32', 'HIGH', 'sap ticks left'),
    ('poison_timer',     0x1d8, 'i32', 'HIGH', '-speed factor per pass; tick at 0, reload CalcMyTimer*5/4'),
    ('blink_count',      0x1dc, 'i32', 'HIGH', 'images left (SetMagicStatus bit12: min(2, t))'),
    ('doom_timer',       0x1ec, 'i32', 'HIGH', '-speed factor per pass; count-1 at 0, reload 32*time_unit/5'),
    ('doom_count',       0x1f0, 'i32', 'HIGH', 'SetMagicStatus bit17: min(99, t); death below 0'),
    ('petrify_timer',    0x1f4, 'i32', 'HIGH', '-speed factor per pass; AddSlowlyStone(+1) at 0'),
    ('petrify_count',    0x1f8, 'i32', 'HIGH', 'stone above 19 (AddSlowlyStone)'),
    ('paralysis_acc',    0x22c, 'i32', 'HIGH', 'recovery accumulator: starts -25600, += (VIT*100+51200)/16'),
    ('sleep_timer',      0x230, 'i32', 'HIGH', '-speed factor per pass; wake roll at 0, reload CalcMyTimer/4'),
    ('sleep_acc',        0x234, 'i32', 'HIGH', 'wake accumulator: starts -25600, += (MND*100+51200)/16'),
    ('confuse_turns',    0x238, 'i32', 'HIGH', 'own turns left (InitATBWait)'),
    ('berserk_turns',    0x23c, 'i32', 'HIGH', 'own turns left (InitATBWait)'),
    ('atb_gauge',        0x408, 'i32', 'HIGH', '+= speed per pass (BattleScaduleMain)'),
    ('atb_threshold',    0x40c, 'i32', 'HIGH', 'max(1, CalcMyTimer * next_turn_pct / 100) (InitATBWait)'),
    ('charge_gauge',     0x410, 'i32', 'HIGH', 'enemy charge after a full ATB'),
    ('charge_len',       0x414, 'i32', 'HIGH', 'time_unit/8'),
    ('dmg_rate2',        0x200, 'i32', 'MED',  'charge: % applied to damage dealt while state bit19'),
    ('boost_a_pct',      0x208, 'i32', 'MED',  'STR/VIT % while act bit2'),
    ('riposte_rate',     0x21c, 'i32', 'MED',  'ChrActionAttack counter chance'),
    ('elem_shift_mode',  0x220, 'i32', 'MED',  'state bit22: 1 weak 2 half 3 null 4 absorb for elem_shift_mask'),
    ('elem_shift_mask',  0x224, 'i32', 'MED',  ''),
    ('boost_b_str_pct',  0x240, 'i32', 'MED',  'STR % while state bit26'),
    ('boost_b_vit_pct',  0x244, 'i32', 'MED',  'VIT % while state bit26'),
    ('phys_out_pct',     0x258, 'i32', 'MED',  'act bit28: physical damage %'),
    ('phys_in_pct',      0x25c, 'i32', 'MED',  'act bit28 of target byte 0xc3 bit4: damage taken %'),
    ('focus_charges',    0x1fc, 'i32', 'MED',  'IsAbilityUse: flags-bit11 commands blocked at >= 3 while state bit19'),
    ('menu_count',       0x2b0, 'i32', 'HIGH', 'SetBtlPlayerAbility: commands in the menu (Memorandom: picks only)'),
    ('menu_commands',    0x2b4, 'i32', 'HIGH', 'int[64] command ids, -1 terminated (SetBtlPlayerAbility)'),
    ('menu_enabled',     0x3b4, 'u8',  'HIGH', 'u8[64] by command id: offered as selectable'),
    ('memorandom_count', 0x3f4, 'i32', 'HIGH', 'Memorandom picks made'),
    ('memorandom_picks', 0x3f8, 'i32', 'HIGH', 'int[4] ability ids picked (reused while act bit29)'),
    ('menu_depth',       0x478, 'i32', 'MED',  'StartSelectCommand clears byte +0x48c+depth'),
    ('leave_one_hp',     0x631, 'u8',  'MED',  'CalcPhysicAttackDmg returns target HP-1'),
    ('set_hp_mode',      0x632, 'u8',  'MED',  'ReflectionDamageOne sets HP instead of subtracting'),
]

#: Status word (+0xb4).  Bit meanings fixed by retail spell/item data
#: (Poisona removes 0x3, Eye Drops 0x4, Echo Herbs 0x8, Mallet 0x10, Maiden's
#: Kiss 0x20, Gold Needle 0x140, Phoenix Down 0x80, Cross 0x4000) and by the
#: AddStatus / ClsStatus side effects.
STATUS_BITS = {
    0: 'poison', 1: 'venom', 2: 'blind', 3: 'silence', 4: 'mini', 5: 'toad',
    6: 'stone', 7: 'ko', 8: 'petrifying', 9: 'berserk', 10: 'confuse', 11: 'sleep',
    12: 'paralyze', 13: 'float', 14: 'curse', 15: 'status15',
}

#: Timed-status index (magic body[22..25] bit, SetMagicStatus case).
TIMED_BITS = {
    0: 'float', 1: 'haste', 2: 'slow', 3: 'stop', 4: 'regen', 5: 'sap',
    6: 'attack_up', 7: 'attack_down', 8: 'protect', 9: 'defense_down',
    10: 'shell', 11: 'mdefense_down', 12: 'image', 13: 'reflect',
    14: 'timed14', 15: 'timed15', 16: 'atb_reset', 17: 'doom',
}

#: state word (+0xb8) bits with known meaning
STATE_BITS = {
    0: 'doom', 1: 'stop', 2: 'image', 3: 'timed14', 4: 'timed15', 5: 'reflect',
    6: 'sap', 7: 'regen', 10: 'off_field_a', 11: 'off_field_b', 13: 'sure_hit',
    14: 'ignore_defense', 15: 'no_row_penalty', 16: 'status_lock', 19: 'charge',
    20: 'damage_halved', 21: 'singing', 22: 'elem_barrier', 24: 'hp_damage_immune',
    25: 'decoy', 26: 'boost_b', 29: 'hp_critical',
}

#: act word (+0xc0) bits with known meaning (docs/formats/battle_resolution.md 2.7)
ACT_BITS = {
    0: 'no_gil', 1: 'nothing_to_steal', 2: 'boost_a', 3: 'boost_int', 4: 'boost_mnd',
    5: 'mp_damage', 6: 'heal', 7: 'drain', 8: 'parry_stance', 10: 'critical',
    11: 'may_critical', 12: 'weapon_status', 13: 'ground_attack', 14: 'misses_float',
    15: 'weapon_specials', 16: 'weapon_drain', 17: 'weapon_heal', 18: 'override_element_only',
    20: 'runic', 25: 'no_spread', 27: 'fusion', 28: 'damage_pct', 29: 'memorandom_picked',
    30: 'memorandom', 31: 'charge_consumed',
}


class Btlact(ByteStruct):
    SIZE = BTLACT_SIZE
    FIELDS = {n: (o, k) for n, o, k, _c, _e in BTLACT_CATALOG}

    def __init__(self, data=None, member=None):
        super().__init__(data)
        object.__setattr__(self, 'member', member)
        object.__setattr__(self, 'hit_by', None)     # +0x4f0: actor that last hit this one
        object.__setattr__(self, 'obj_visible', None)  # (*(+0x648))+0x8e: model drawn; None = no object
        object.__setattr__(self, 'obj_size', None)     # (*(+0x648))+0x64/+0x68 floats (w, h): cursor order
        object.__setattr__(self, 'obj_pos', None)      # (*(+0x648))+0x1c/+0x20/+0x28/+0x2c floats: sprite target/current
        object.__setattr__(self, 'obj_box', None)      # (*(+0x648))+0xb0/+0xb4 floats (w, h): CheckEnemyPosition

    def ptr(self, bt, off):
        """Actor pointer field (see PTR_SLOT): the model keeps slot + 1 (0 = null)."""
        v = int.from_bytes(self.b[off:off + 8], 'little')
        return bt.actors.get(v - 1) if 0 < v <= 13 else None

    def set_ptr(self, off, x):
        self.b[off:off + 8] = (0 if x is None else x.party_slot + 1).to_bytes(8, 'little')

    def set_slot_ptr(self, bt, off, slot: int):
        """Store ``BC + slot·0x840 + 0x1a8`` for a target-list entry: an actor, or one of
        the list's pseudo entries (−2 all party, −4 all monsters, −6 everyone, −1 none),
        which the model keeps as the handle slot + 1 (≤ 0)."""
        if 0 <= slot <= 12:
            self.set_ptr(off, bt.actors.get(slot))
        elif PSEUDO_MIN <= slot <= -1:
            self.b[off:off + 8] = (slot + 1).to_bytes(8, 'little', signed=True)
        else:
            raise NotImplementedError(f'actor pointer to slot {slot}')

    def timer(self, k):
        return self.i32(0x1b0 + 4 * k)

    def timed_time(self, bit):
        return self.i32(0xec + 4 * bit)


class Member(ByteStruct):
    """MEMBER_STATUS (0x4c4 bytes, GameClass + 0x1a180 + idx*0x4c4) — battle subset."""
    SIZE = MEMBER_SIZE
    FIELDS = {
        'dominant_hand': (0x033, 'u8'),
        'job': (0x034, 'u8'),
        'equip0': (0x04e, 'i16'), 'equip1': (0x050, 'i16'), 'equip2': (0x052, 'i16'),
        'equip3': (0x054, 'i16'), 'equip4': (0x056, 'i16'),
        'level_idx': (0x114, 'i8'),
        'flags_124': (0x124, 'u32'), 'equip_types': (0x128, 'u32'),
        'ability_flags': (0x12c, 'u32'),
        'hp_absorb_pct': (0x144, 'i32'), 'mp_convert_pct': (0x148, 'i32'),
        'phys_rev': (0x184, 'i32'), 'mag_rev': (0x188, 'i32'), 'mag_cat_pct': (0x198, 'i32'),
        'atk_hp_bonus': (0x1a0, 'i32'), 'atk_lowhp_bonus': (0x1a4, 'i32'),
        'base_hp': (0x1d4, 'i32'), 'base_mp': (0x1d8, 'i32'), 'base_str': (0x1dc, 'i32'),
        'base_spd': (0x1e0, 'i32'), 'base_vit': (0x1e4, 'i32'), 'base_int': (0x1e8, 'i32'),
        'base_mnd': (0x1ec, 'i32'),
        'max_hp': (0x1f0, 'i32'), 'max_mp': (0x1f4, 'i32'), 'str': (0x1f8, 'i32'),
        'spd': (0x1fc, 'i32'), 'vit': (0x200, 'i32'), 'int': (0x204, 'i32'), 'mnd': (0x208, 'i32'),
        'attack': (0x20c, 'i32'), 'hit': (0x210, 'i32'), 'defense': (0x214, 'i32'),
        'evade': (0x218, 'i32'), 'mdef': (0x21c, 'i32'), 'mevade': (0x220, 'i32'),
        'element': (0x244, 'i16'), 'elem_weak': (0x246, 'i16'), 'elem_half': (0x248, 'i16'),
        'elem_null': (0x24a, 'i16'), 'elem_absorb': (0x24c, 'i16'), 'race_killer': (0x24e, 'i16'),
        'race': (0x250, 'i16'), 'race_resist': (0x252, 'i16'),
        'add_status': (0x254, 'i32'), 'status_immune': (0x25c, 'i32'), 'auto_timed': (0x260, 'i32'),
    }


class Item(ByteStruct):
    """In-memory item struct (0x60 bytes, GameClass + 0x25380 + id*0x60)."""
    SIZE = ITEM_SIZE
    FIELDS = {
        'type': (0x10, 'u8'), 'price': (0x14, 'u32'), 'use_category': (0x18, 'u8'),
        'ability': (0x19, 'u8'), 'field_event': (0x1a, 'u16'), 'use_magic': (0x1c, 'i16'),
        'item_power': (0x1e, 'u8'), 'target_class': (0x1f, 'u8'), 'use_flags': (0x20, 'u16'),
        'flags': (0x26, 'u16'), 'element': (0x28, 'u8'),
        'elem_weak': (0x29, 'u8'), 'elem_half': (0x2a, 'u8'), 'elem_null': (0x2b, 'u8'),
        'elem_absorb': (0x2c, 'u8'), 'status_immune': (0x2e, 'i16'), 'add_status_rate': (0x30, 'u8'),
        'race_killer': (0x31, 'u8'), 'auto_timed': (0x34, 'u32'),
        'power': (0x38, 'i16'), 'acc_or_evade': (0x3a, 'i16'), 'mdef': (0x3c, 'i16'), 'mevade': (0x3e, 'i16'),
        'str': (0x40, 'i16'), 'spd': (0x42, 'i16'), 'vit': (0x44, 'i16'), 'int': (0x46, 'i16'),
        'mnd': (0x48, 'i16'), 'mod_type': (0x4a, 'i16'), 'mod_value': (0x4c, 'i16'),
        'job_mask': (0x5c, 'u32'),
    }

    @classmethod
    def from_body(cls, body):
        """GameClass::LoadItemData body -> struct (oracle-probed, every byte)."""
        it = cls()
        be16 = lambda i: (body[i] << 8) | body[i + 1]   # noqa: E731
        sx = lambda v: v - 256 if v & 0x80 else v       # noqa: E731
        it.type = body[0]
        it.price = int.from_bytes(body[1:5], 'big')
        it.use_category = body[5]
        it.ability = body[6]
        it.put(0x1a, be16(7), 'u16')
        it.put(0x1c, be16(9), 'u16')
        it.b[0x1e] = body[11]
        it.b[0x1f] = body[12]
        it.put(0x20, be16(13), 'u16')
        it.put(0x22, be16(15), 'u16')
        it.put(0x24, be16(17), 'u16')
        it.put(0x26, be16(19), 'u16')
        it.b[0x28] = body[21]        # weapon element ...
        it.b[0x29] = body[21]        # ... and armour weakness: the SAME byte (ARM-verified)
        it.b[0x2a] = body[22]
        it.b[0x2b] = body[23]
        it.b[0x2c] = body[24]
        it.put(0x2e, be16(25), 'u16')
        it.b[0x30] = body[27]
        it.b[0x31] = body[28]
        it.set32(0x34, be16(29) | (body[31] << 16))
        for k in range(4):
            it.put(0x38 + 2 * k, body[32 + k], 'u16')
        for k in range(5):
            it.put(0x40 + 2 * k, sx(body[36 + k]), 'i16')
        it.put(0x4a, body[41], 'u16')
        for k in range(6):
            it.put(0x4c + 2 * k, body[42 + k], 'u16')
        it.put(0x58, be16(48), 'u16')
        it.put(0x5a, sx(body[50]), 'i16')
        it.set32(0x5c, be16(51) | (body[53] << 16))
        return it


class Magic(ByteStruct):
    """In-memory MGC_DATA (0x58 bytes, *(GameClass+0x343c0) + id*0x58)."""
    SIZE = MAGIC_SIZE
    FIELDS = {
        'category': (0x10, 'u8'), 'level': (0x11, 'u8'), 'price': (0x14, 'u32'),
        'cost_type': (0x18, 'u8'), 'mp_cost': (0x19, 'u8'), 'hit': (0x1a, 'u8'),
        'x1c': (0x1c, 'u16'), 'x1e': (0x1e, 'u16'), 'target_flags': (0x20, 'u8'),
        'effect_kind': (0x22, 'u8'), 'mode': (0x24, 'u8'), 'hp_basis': (0x26, 'u8'),
        'formula': (0x28, 'u8'), 'power': (0x2a, 'u8'), 'factor': (0x2c, 'u8'),
        'field_mask': (0x2e, 'u8'), 'timed_time': (0x32, 'u8'), 'special': (0x34, 'u8'),
        'script': (0x36, 'u16'), 'timed_mask': (0x38, 'u32'), 'x3c': (0x3c, 'u8'),
        'element': (0x3d, 'u8'), 'status_mode': (0x3e, 'u8'), 'status_mask': (0x40, 'u16'),
        'flags': (0x42, 'u16'), 'target_class': (0x44, 'u8'),
    }

    @classmethod
    def from_body(cls, body):
        """GameClass::LoadMagicData body -> struct (oracle-probed, every byte)."""
        m = cls()
        be16 = lambda i: (body[i] << 8) | body[i + 1]   # noqa: E731
        m.b[0x10] = body[0]
        m.b[0x11] = body[1]
        m.set32(0x14, int.from_bytes(body[2:6], 'big'))
        m.b[0x18] = body[6]
        m.b[0x19] = body[7]
        m.b[0x1a] = body[8]
        m.put(0x1c, be16(9), 'u16')
        m.put(0x1e, be16(11), 'u16')
        m.b[0x20] = body[13]
        m.b[0x44] = body[14]
        for i, o in enumerate((0x22, 0x24, 0x26, 0x28, 0x2a, 0x2c, 0x2e)):
            m.b[o] = body[15 + i]
        m.set32(0x38, int.from_bytes(body[22:26], 'big'))
        m.b[0x32] = body[26]
        m.b[0x34] = body[27]
        m.put(0x36, be16(28), 'u16')
        m.b[0x3c] = body[30]
        m.b[0x3d] = body[31]
        m.b[0x3e] = body[32]
        m.put(0x40, be16(33), 'u16')
        m.put(0x42, be16(35), 'u16')
        m.put(0x46, be16(37), 'u16')
        m.b[0x4e] = body[39]
        m.put(0x48, be16(40), 'u16')
        m.b[0x4f] = body[42]
        m.put(0x4a, be16(43), 'u16')
        m.b[0x50] = body[45]
        m.b[0x4c] = body[46]
        m.b[0x51] = body[47]
        for k in range(4):
            m.b[0x52 + k] = body[48 + k]
        m.put(0x56, be16(52), 'u16')
        return m


class Monster(ByteStruct):
    """In-memory monster struct (0x50 bytes, *(GameClass+0x34398) + id*0x50)."""
    SIZE = MONSTER_SIZE
    FIELDS = {
        'level': (0x08, 'u8'), 'x09': (0x09, 'u8'), 'hp': (0x0c, 'i32'), 'exp': (0x10, 'i32'),
        'gil': (0x14, 'i32'), 'ap': (0x18, 'u8'),
        'weapon_atk': (0x19, 'u8'), 'power': (0x1a, 'u8'), 'hit': (0x1b, 'u8'),
        'defense': (0x1c, 'u8'), 'evade': (0x1d, 'u8'), 'mdef': (0x1e, 'u8'), 'mevade': (0x1f, 'u8'),
        'phys_taken_pct': (0x20, 'u8'), 'mag_taken_pct': (0x21, 'u8'),
        'spd_min': (0x22, 'u8'), 'spd_max': (0x23, 'u8'), 'magic_stat': (0x24, 'u8'),
        'flags': (0x25, 'u8'), 'race': (0x26, 'u8'),
        'elem_weak': (0x27, 'u8'), 'elem_half': (0x28, 'u8'), 'elem_null': (0x29, 'u8'),
        'elem_absorb': (0x2a, 'u8'), 'add_status': (0x2c, 'i16'), 'add_status_rate': (0x2e, 'u8'),
        'status_immune': (0x30, 'i16'), 'timed_immune': (0x34, 'u32'), 'auto_timed': (0x38, 'u32'),
        'drop_rate': (0x3c, 'u8'), 'steal_rate': (0x3f, 'u8'), 'steal_item': (0x44, 'i16'),
        'model_id': (0x46, 'i16'), 'model_variant': (0x48, 'i8'), 'model_sub': (0x49, 'i8'),
    }

    @classmethod
    def from_body(cls, body):
        """GameClass::LoadMonsterData body -> struct (oracle-probed, every byte)."""
        m = cls()
        m.b[0x08] = body[0]
        m.b[0x09] = body[1]
        for dst, src in ((0x0c, 2), (0x10, 6), (0x14, 10)):
            m.set32(dst, int.from_bytes(body[src:src + 4], 'big'))
        m.b[0x18] = body[14]
        for k in range(18):                      # body[15..32] -> +0x19..+0x2a
            m.b[0x19 + k] = body[15 + k]
        m.put(0x2c, int.from_bytes(body[33:35], 'big'), 'u16')
        m.b[0x2e] = body[35]
        m.put(0x30, int.from_bytes(body[36:38], 'big'), 'u16')
        m.set32(0x34, int.from_bytes(body[38:42], 'big'))
        m.set32(0x38, int.from_bytes(body[42:46], 'big'))
        m.b[0x3c] = body[46]
        m.b[0x3d] = body[47]
        m.put(0x40, int.from_bytes(body[48:50], 'big'), 'u16')
        m.b[0x3e] = body[50]
        m.put(0x42, int.from_bytes(body[51:53], 'big'), 'u16')
        m.b[0x3f] = body[53]
        m.put(0x44, int.from_bytes(body[54:56], 'big'), 'u16')
        m.put(0x46, int.from_bytes(body[56:58], 'big'), 'u16')
        m.b[0x48] = body[58]
        m.b[0x49] = body[59]
        m.put(0x4a, int.from_bytes(body[60:62], 'big'), 'u16')
        m.put(0x4c, int.from_bytes(body[62:64], 'big'), 'u16')
        return m


class Rng:
    """GameClass::Rand(n) = (GetRand() & 0x7fffffff) % n; Rand(0) = 0 without a draw.

    ``raw`` is the sequence of GetRand() values (libc ``rand()`` in the game).
    ``used`` records the draws, so a model's RNG consumption can be compared
    with the original's.
    """

    def __init__(self, raw=()):
        self.raw = list(raw)
        self.pos = 0
        self.used = []

    def _next(self):
        v = self.raw[self.pos] if self.pos < len(self.raw) else 0
        self.pos += 1
        self.used.append(v)
        return v

    def rand(self, n):
        n = s32(n)
        if n == 0:
            return 0
        u = self._next() & 0x7FFFFFFF
        return u % abs(n)


#: BattleClass scalar fields carried by oracle vectors (name -> (offset, size)).
BCX = {
    'hp_regen_timer': (0x14c, 4), 'mp_regen_timer': (0x150, 4), 'field_element': (0x154, 4),
    'field_element_turns': (0x15c, 4), 'atb_base': (0x7e8c, 4), 'wait_flags': (0x7df4, 4),
    'wait_time': (0x7df8, 4), 'dmg_phase': (0x7db0, 1), 'dmg_phase_hold': (0x7db1, 1),
    'regen_display': (0x7db3, 1), 'apply_pending': (0x7db4, 1), 'apply_flag': (0x7db5, 1),
    'script_hold': (0x6e7c, 1), 'bg_dirty': (0x20, 1), 'start_flags': (0x7de8, 4),
    'control_flags': (0x7dec, 4), 'wait_mode': (0x6e0d, 1), 'menu_busy': (0x7c4c, 1),
    'menu_depth': (0x6e18, 4), 'hooks_off': (0x8b8c, 1), 'formation_script': (0x8bc0, 4),
    'tick_count': (0x7dc0, 4), 'enemy_turns': (0x7e80, 4), 'cmd_head': (0x8058, 4),
    'cmd_tail': (0x805c, 4), 'menu_tail': (0x7fec, 4), 'menu_head': (0x7fe8, 4),
    'phase': (0x6dfc, 4), 'phase_step': (0x6e00, 4), 'phase_timer': (0x6e04, 4), 'phase_timer2': (0x6e08, 4), 'battle_menu_on': (0x6e0c, 1),
    'enemy_count': (0x7e00, 4), 'exp_total': (0x7e04, 4), 'gil_total': (0x7e08, 4), 'ap_total': (0x7e0c, 4),
    'pending_count': (0x8134, 4), 'drop_count': (0x7e2c, 4),
    'script_display': (0x7db2, 1), 'dmg_wait_force': (0x6e7d, 1), 'hit_effect': (0x7db6, 1),
    'script_top': (0x81c0, 4), 'seq': (0x8130, 4), 'msg_unit': (0x7de4, 4), 'msg_timer': (0x7d70, 4),
    'play_action': (0x81c4, 4), 'target_mask': (0x7e98, 4), 'bsc_x81c8': (0x81c8, 4),
    'auto_on': (0x6e35, 1),
}
#: BTLACT fields holding BTLACT pointers; the model image stores slot + 1 there
#: (0 = null) and the oracle translates: +0x448..+0x467 the current action's chosen
#: target per pass, +0x4a0..+0x4bf the queued command's, +0x618 the BSC action target.
PTR_SLOT = (0x448, 0x450, 0x458, 0x460, 0x4a0, 0x4a8, 0x4b0, 0x4b8, 0x618)
#: BattleClass screen-effect / shake words BC+0x50..+0x118 (three 0x2c-byte layers A +0x50,
#: C +0x7c, B +0xa8; the shake blocks +0xe4 and +0x100).  Words that have a named ``Battle``
#: attribute use it; the others live in ``Battle.bc_words`` (offset -> s32).
BCW_ATTR = {0x50: 'screen_fx1', 0x54: 'fx1_54', 0x58: 'fx1_58', 0x5c: 'fx1_5c', 0x60: 'fx1_60',
            0x64: 'fx1_64', 0x68: 'fx1_68',
            0xa8: 'screen_fx2', 0xac: 'fx2_ac', 0xb0: 'fx2_b0', 0xb4: 'fx2_b4', 0xb8: 'fx2_b8',
            0xbc: 'fx2_bc', 0xc0: 'fx2_c0',
            0xe4: 'shake_e4', 0xe8: 'shake_e8', 0xec: 'shake_ec', 0xf0: 'shake_f0', 0xf4: 'shake_f4',
            0xf8: 'shake_f8', 0xfc: 'shake_fc'}
BCW_OFFS = tuple(range(0x50, 0x11c, 4))
#: lowest pseudo slot a target-list entry can name (−6 everyone)
PSEUDO_MIN = -6
#: BattleScene / result-window / EndBattle scalars (name -> (offset, size)), carried by the
#: ``result`` / ``endbattle`` / ``scene`` routine vectors (``state.scene`` / ``expect.scene``).
SCENE = {'scene_state': (0x6de8, 4), 'main_state': (0x6dec, 4), 'scene_count': (0x6df0, 4),
         'scene_step': (0x6df4, 4), 'scene_timer': (0x6df8, 4), 'scene_frames': (0x7dbc, 4),
         'bottom_msg': (0x7d78, 1), 'bottom_msg2': (0x7d79, 1), 'bottom_count': (0x7d88, 4),
         'bottom_line': (0x7d8c, 4), 'result_wait': (0x38, 1), 'result_x3c0': (0x3c, 1),
         'result_x3c1': (0x3d, 1), 'result_x3c2': (0x3e, 1), 'result_wait_mode': (0x3f, 1),
         'result_wait_timer': (0x40, 4), 'return_mode': (0x8bb0, 4), 'encounter_flags': (0x7dd4, 4),
         'start_flags': (0x7de8, 4), 'wait_flags': (0x7df4, 4), 'control_flags': (0x7dec, 4),
         'msg_on': (0x7c6c, 1)}
#: GameClass scalars carried the same way (name -> (offset, size)).
GCX = {'cfg_active': (0x1a14c, 4), 'exp_rate': (0x169d4, 4), 'gil_rate': (0x169d8, 4), 'ap_rate': (0x169dc, 4)}


#: TARGET_SAVE memory BC+0x89cc: slot k's list = words 13k..13k+12, its count = word 104+k
#: (BC+0x8b6c + 4k).  Words below TSAVE_WORDS are stored in ``Battle.tsave``; slot 8's count
#: and list tail (words 112..116, BC+0x8b8c..+0x8ba0) alias ``hooks_off``, ``hook0_done[13]``
#: and six bytes after them (``Battle.tsave_pad``) — retail layout, see bsc_exec.tsave_get
TSAVE_WORDS = 112
TSAVE_COUNT = 104


class OriginalNullDeref(RuntimeError):
    """The original dereferences a NULL BTLACT pointer at this point — a SIGSEGV on a
    device.  Raised instead of guessing a result.  The ARM oracle cannot see such a
    crash by itself (the .so is mapped at address 0, so NULL + offset is readable and
    writable); ``tools/arm_harness.py`` ``null_guard`` detects it and the whole-action
    oracle requires the model to raise this exactly when the original went through NULL.

    Known instance (``battle_resolution.md`` §8.9.6): a physical swing whose chosen
    target still carries result bit2 (reflected) from an earlier spell, after
    ``SetAtkTargetBuf`` cleared the alternates BC+0x7f80 — only reachable when the
    apply step (``ReflectionDamage``, which clears bit2) was skipped because a battle
    script holds the damage phase (BC+0x7db0 script hold) and never applied it."""


def deref(x, where: str):
    """``x`` when it is an actor, :class:`OriginalNullDeref` when the original would
    dereference NULL (``where`` names the routine and the pointer)."""
    if x is None:
        raise OriginalNullDeref(where)
    return x


def call(bt, name, fn, *args):
    """Run the model of ``name`` when the case executes it natively (``bt.native``),
    otherwise record it as an out-of-scope hook (and return 0, like the oracle stub).
    ``bt.overrides`` (name -> fn, empty by default) lets a *sandbox* substitute a routine
    — e.g. a stand-in AI — without touching the verified models; oracle runs never set it."""
    if name in bt.native:
        fn = bt.overrides.get(name, fn)
        r = fn(*args)
        return 0 if r is None else r
    bt.hook(name)
    return 0


class Battle:
    """The BattleClass fields and GameClass tables the resolution code reads.

    ``hooks`` records calls the models make into routines that are outside the
    resolution contract (animation, command queue, death handling ...), in the
    same order the original makes them, so the oracle can compare call traces.
    """

    def __init__(self, rng=None, items=None, magic=None):
        self.rng = rng or Rng()
        self.items = items if items is not None else {}      # id -> Item
        self.magic = magic if magic is not None else {}      # id -> Magic
        self.side_mod = [[0] * 6 for _ in range(2)]          # BC+0x11c: [side][k] percent
        self.side_mod2 = [[0] * 6 for _ in range(2)]         # BC+0x160 (bardsong-type)
        self.field_element = 0                               # BC+0x154
        self.field_element_pct = 0                           # BC+0x158
        self.field_element_turns = 0                         # BC+0x15c
        self.field_magic = 0                                 # BC+0x7db8 (CalcActivateParam input)
        self.time_unit = 0                                   # BC+0x7de0
        self.atb_base = 0                                    # BC+0x7e8c
        self.flags_7df0 = 0                                  # BC+0x7df0 (bit16 = break damage limit)
        self.both_hand = {}                                  # (hand, party_slot) -> bool (MenuClass::IsBothHand)
        self.targets = []                                    # BC+0x7f08 count / +0x7f10 pointers
        self.alt_targets = []                                # BC+0x7f80: per-target alternate (reflect bounce)
        self.cur_targets = []                                # BC+0x7e9c count / +0x7ea0: resolved list
        # periodic-status / damage-phase fields (CheckChrStatusInterval, BattleScadule)
        self.hp_regen_timer = 0                              # BC+0x14c: side HP tick every 4*time_unit (16/pass)
        self.mp_regen_timer = 0                              # BC+0x150: side MP tick
        self.wait_flags = 0                                  # BC+0x7df4 (bit1 = wait timer +0x7df8 running)
        self.wait_time = 0                                   # BC+0x7df8
        self.dmg_phase = 0                                   # BC+0x7db0 (u8): DamageActionExec pending
        self.dmg_phase_hold = 0                              # BC+0x7db1 (u8)
        self.regen_display = 0                               # BC+0x7db3 (u8): regen-style numbers
        self.apply_pending = 0                               # BC+0x7db4 (u8): ReflectionDamage pending
        self.apply_flag = 0                                  # BC+0x7db5 (u8)
        self.script_hold = 0                                 # BC+0x6e7c (u8): script owns the apply step
        self.bg_dirty = 0                                    # BC+0x20 (u8)
        self.script_display = 0                              # BC+0x7db2 (u8): BSC F7; cleared by DamageActionExec
        self.dmg_wait_force = 0                              # BC+0x6e7d (u8): one-shot "wait for the numbers"
        self.hit_effect = 0                                  # BC+0x7db6 (u8): a hit effect was started
        self.start_flags = 0                                 # BC+0x7de8: bit0 preemptive, bit1 sneak attack, bit2 back attack
        # scheduler (BattleScaduleMain)
        self.control_flags = 0                               # BC+0x7dec (bank-5 battle control bits)
        self.wait_mode = 0                                   # BC+0x6e0d (u8): wait-mode ATB
        self.menu_busy = 0                                   # BC+0x7c4c (u8)
        self.menu_depth = 0                                  # BC+0x6e18
        self.cfg_active = 0                                  # GameClass+0x1a14c (config: 0 = wait mode honoured)
        self.hooks_off = 0                                   # BC+0x8b8c (u8): no per-actor init hooks
        self.hook0_done = [0] * 13                           # BC+0x8b8d[13] (u8)
        self.formation_script = 0                            # BC+0x8bc0
        self.tick_count = 0                                  # BC+0x7dc0: scheduler passes that reached the ATB
        self.enemy_turns = 0                                 # BC+0x7e80
        self.cmd_queue = [None] * 13                         # BC+0x8060[13]: actors ready to act (ring)
        self.cmd_head = 0                                    # BC+0x8058
        self.cmd_tail = 0                                    # BC+0x805c
        self.menu_queue = [None] * 13                        # BC+0x7ff0[13]: players waiting for a command
        self.menu_tail = 0                                   # BC+0x7fec
        self.menu_head = 0                                   # BC+0x7fe8
        # death / result bookkeeping
        self.phase = 0                                       # BC+0x6dfc: 2 main, 3 win, 4 lose, 5 escape, 6 end
        self.phase_step = 0                                  # BC+0x6e00
        self.phase_timer = 0                                 # BC+0x6e04
        self.phase_timer2 = 0                                # BC+0x6e08
        self.battle_menu_on = 0                              # BC+0x6e0c (u8)
        self.enemy_count = 0                                 # BC+0x7e00: living enemies
        self.exp_total = 0                                   # BC+0x7e04
        self.gil_total = 0                                   # BC+0x7e08
        self.ap_total = 0                                    # BC+0x7e0c
        self.party_bonus = [0] * 5                           # BC+0x7e18.. (member +0x164,+0x160,+0x168,+0x16c,+0x170)
        self.drop_count = 0                                  # BC+0x7e2c: distinct items dropped
        self.drop_items = [0] * 10                           # BC+0x7e30[10]
        self.drop_nums = [0] * 10                            # BC+0x7e58[10]
        self.pending = [-1] * 13                             # BC+0x8138[13]: slots with an action in flight
        self.pending_count = 0                               # BC+0x8134
        self.script_top = 0                                  # BC+0x81c0: index of the running BSC frame (-1 = none)
        self.frame_seq = [0] * 32                            # BC+0x81d4+0x2c*i: frame i's sequence number (32 frames)
        self.seq = 0                                         # BC+0x8130: newest action/script sequence number
        self.msg_unit = 0                                    # BC+0x7de4: message-speed unit (config GameClass+0x1a154)
        self.msg_timer = 0                                   # BC+0x7d70: top-message timer (−1 = unset)
        self.play_action = 0                                 # BC+0x81c4: play action of the next monster action
        self.target_mask = 0                                 # BC+0x7e98: mask of the last SetAtkTargetBuf
        self.menu_actor = None                               # BC+0x6e20: actor whose command menu is open
        self.auto_on = 0                                     # BC+0x6e35: Auto-battle toggle (copied from the battle UI)
        self.commands = {}                                   # id -> Command (GameClass::GetCommandAbilityData)
        self.bsc_offsets = {}                                # script id -> bank-0 record offset in bsc.dat
        self.bsc_x81c8 = 0                                   # BC+0x81c8 (zeroed when a frame is pushed)
        self.exp_rate = 0                                    # GameClass+0x169d4 (%)
        self.gil_rate = 0                                    # GameClass+0x169d8 (%)
        self.ap_rate = 0                                     # GameClass+0x169dc (%)
        self.bsc_hooks = {}                                  # script id -> (hook0..3) s16 (bank 0 record header)
        self.native = frozenset()                            # routines executed by their model instead of a hook
        self.monsters = {}                                   # id -> Monster (GameClass::GetEnemyData)
        self.stolen_gil = 0                                  # BC+0x7e10 (ATTACK sub 5)
        self.stolen_item = 0                                 # BC+0x7e14
        self.wait_count = 0                                  # BC+0x6ce8
        self.actors = {}                                     # slot -> Btlact (all 13 BattleClass actors)
        self.party_count = 0                                 # g_ActivePartyCount
        # action layer (ffd.battle.action)
        self.frames = [None] * 32                            # BC+0x81cc+0x2c*i: BSC frames (whole-action VM)
        self.bsc_image = b''                                 # bsc.dat image the frames' pc index
        self.bsc_offsets1 = {}                               # script id -> bank-1 record offset
        self.move_results = []                               # MovePos return values, in call order
        self.move_pos = 0
        self.msg_on = 0                                      # BC+0x7c6c (u8): top message shown
        self.msg_icon = 0                                    # BC+0x7d74: top-message icon
        self.cover_count = 0                                 # BC+0x7f78: CheckProtect coverers
        self.fusion_count = 0                                # GameClass+0x4ddf0: Fusion table size
        self.fusions = []                                    # *(GC+0x4ddf8): (magic, rate, type_a, id_a, type_b, id_b)
        self.bc_words = {}                                   # BC+0x50..+0x118 words without an attribute (BCW_ATTR)
        self.bag_side = 0                                    # GC+0x21730 (Light 0 / Dark 1)
        self.bag_magic = {}                                  # side -> 32 B shared learned-magic bits (GC+0x21494)
        self.bag_abilities = {}                              # side -> 16 B shared learned-ability bits (GC+0x214f4)
        self.magic_links = []                                # boot §10 (*(GC+0x4de68)): (spell, learned-if spell)
        self.bag = {}                                        # item id -> count (GameClass+0x25338 table)
        # escape / frame gate (ffd.battle.escape)
        self.escape_held = 0                                 # UI: Escape button pressed byte (BC+0x6e40 → +0xb0 → [3] +0x12)
        self.escape_count = 0                                # BC+0x7e84: frames the button has counted
        self.escape_frames = 0                               # BC+0x7e88: frames needed (InitBtlStatus)
        self.main_state = 0                                  # BC+0x6dec: BattleMain state (4 = EndBattle)
        self.bottom_msg = 0                                  # BC+0x7d78 (u8): bottom (story) message shown
        self.bottom_msg2 = 0                                 # BC+0x7d79 (u8)
        self.result_wait = 0                                 # BC+0x38 (u8): result window waits for input
        self.result_wait_mode = 0                            # BC+0x3f (u8)
        self.result_wait_timer = 0                           # BC+0x40
        self.screen_fx1 = 0                                  # BC+0x50: screen effect A mode word
        self.screen_fx2 = 0                                  # BC+0xa8: screen effect B mode word (fades)
        self.fx2_ac = self.fx2_b0 = self.fx2_b4 = 0          # BC+0xac/+0xb0/+0xb4: effect B parameters
        self.fx2_b8 = self.fx2_bc = self.fx2_c0 = 0          # BC+0xb8/+0xbc/+0xc0
        self.hooks = []
        self.overrides = {}                                  # sandbox-only routine substitutes (see call)
        # victory (ffd.battle.victory — BattleScaduleWin)
        self.result_x3c = [0, 0, 0]                          # BC+0x3c..+0x3e (u8): result-window bytes
        self.encounter_flags = 0                             # BC+0x7dd4 (ScriptEncount: bit1 defeat allowed, bit2 keep BGM, bit3)
        self.return_mode = 0                                 # BC+0x8bb0: GameClass::ModeChange after the battle (1 = Game Over)
        self.win_learned = []                                # GameClass+0x17654 / +0x1806c kind / +0x1766c id
        self.gc_results = {}                                 # stubbed GameClass answers, in call order
        self.touch = 0                                       # UI: screen touched this frame (IsBtlWait result window)
        # battle start (ffd.battle.start: InitBtl)
        self.formation = []                                  # BC+0x6cec / +0x6cf0: (monster id, x, y, flags) ≤ 8
        self.formation_party = None                          # BC+0x8bb8: None or per party slot [chara, script]
        self.party_ids = [-1] * 8                            # GameClass+0x21428 + side·0x20: party slot → character
        self.battle_speed = 2                                # GameClass+0x1a150 (0..5)
        self.msg_speed = 0                                   # GameClass+0x1a154 (0..5)
        self.battle_bgm = 0                                  # BC+0x7dd0
        self.model_boxes = {}                                # (model, sub) → (w, h): SetBtlEnemyModel's object size
        self.drop_x7e7c = 0                                  # BC+0x7e7c (zeroed by InitDropData)
        # BattleScene (ffd.battle.victory: the result window, EndBattle)
        self.scene_state = 0                                 # BC+0x6de8: the state BattleScene runs (follows main_state)
        self.scene_count = 0                                 # BC+0x6df0: state-1 fade counter
        self.scene_step = 0                                  # BC+0x6df4: result-window step (0 / 2 / 100)
        self.scene_timer = 0                                 # BC+0x6df8: result-window close counter
        self.scene_frames = 0                                # BC+0x7dbc: frames in the battle scene
        self.bottom_count = 0                                # BC+0x7d88: bottom-message lines
        self.bottom_line = 0                                 # BC+0x7d8c
        self.bottom_table = None                             # BC+0x7d80: None, or [allocated?] per line
        self.gc_pos = {}                                     #   (LevelUp / AddAp / IsMemberAddApEnable)
        # battle-script state (ffd.battle.bsc_exec)
        self.bsc_vars = {}                                   # BC+0x87cc + 4k: battle variables
        self.bsc_flags = {}                                  # BC+0x874c + k: battle flag bytes
        self.bsc_x6e7b = 0                                   # BC+0x6e7b (u8): control flag 0x8001
        self.bsc_other100 = 0                                # BC+0x8bc4 (other value 100)
        self.party_joins = 0                                 # BC+0x7dfc (other value 0x68)
        self.roster = {}                                     # chara -> Member: GameClass+0x1a180 + chara·0x4c4
        self.game_mode = 0                                   # GameClass+8 (SetBtlPlayerParam row placement)
        self.obj_pool = None                                 # free MtxObjCtrls in GetObjManager()'s pool (None = plenty)
        # TARGET_SAVE / TARGET_LOAD memory, flat: BC+0x89cc + 4i (i < TSAVE_WORDS).  Slot k's
        # list is words 13k.., its count word 104+k (BC+0x8b6c) — slot 8's list overlaps the
        # counts (retail layout, reproduced as is)
        self.tsave = [0] * TSAVE_WORDS
        self.tsave_pad = bytearray(6)                        # BC+0x8b9a..+0x8b9f (unnamed)
        self.saved_targets = []                              # BC+0x6d78 count / +0x6d80: TARGET 0xfe source
        self.evp_on = self.evp_a = self.evp_b = self.evp_c = 0   # BC+0x81a8 u8, +0x81ac, +0x81b0, +0x81b4 (EVENT_PARAM)
        self.shake_e4 = self.shake_e8 = self.shake_ec = self.shake_f0 = 0   # BC+0xe4..+0xfc (SHAKE)
        self.shake_f4 = self.shake_f8 = self.shake_fc = 0
        self.fx1_54 = self.fx1_58 = self.fx1_5c = 0          # BC+0x54..+0x68: screen effect A parameters
        self.fx1_60 = self.fx1_64 = self.fx1_68 = 0
        self.color_table = None                              # GameClass::_color_tbl (read from the .so)
        self.color_missing = False
        self.bg_effects = {}                                 # BC+0x28 + 8·slot: running BG effects (presentation)
        self.ui_auto = None                                  # battle UI Auto toggle (BSC F3); None = no UI

    @property
    def break_limit(self):
        return bool(self.flags_7df0 & 0x10000)

    @break_limit.setter
    def break_limit(self, v):
        self.flags_7df0 = (self.flags_7df0 | 0x10000) if v else (self.flags_7df0 & ~0x10000)

    def command(self, cid):
        from .commands import Command
        return self.commands.get(cid) or Command()

    @property
    def cur_targets(self):
        """The resolved list BC+0x7e9c count / +0x7ea0.  ``cur_stale`` = non-null entries
        remain past the count (only TARGET_LOAD shrinks the count without clearing the
        list; every other writer rebuilds it, so assigning resets the flag)."""
        return self._cur_targets

    @cur_targets.setter
    def cur_targets(self, v):
        self._cur_targets = v
        self.cur_stale = False

    @property
    def result_x3c0(self):
        return self.result_x3c[0]

    @result_x3c0.setter
    def result_x3c0(self, v):
        self.result_x3c[0] = v & 0xff

    @property
    def result_x3c1(self):
        return self.result_x3c[1]

    @result_x3c1.setter
    def result_x3c1(self, v):
        self.result_x3c[1] = v & 0xff

    @property
    def result_x3c2(self):
        return self.result_x3c[2]

    @result_x3c2.setter
    def result_x3c2(self, v):
        self.result_x3c[2] = v & 0xff

    def bcw(self, off: int) -> int:
        """BattleClass word at ``off`` (screen layers / shakes, BC+0x50..+0x118)."""
        name = BCW_ATTR.get(off)
        v = getattr(self, name) if name else self.bc_words.get(off, 0)
        v &= 0xFFFFFFFF
        return v - (1 << 32) if v & 0x80000000 else v

    def set_bcw(self, off: int, v: int) -> None:
        v &= 0xFFFFFFFF
        v = v - (1 << 32) if v & 0x80000000 else v
        name = BCW_ATTR.get(off)
        if name:
            setattr(self, name, v)
        else:
            self.bc_words[off] = v

    def mgc(self, mid: int):
        """GameClass::GetMgcData (a zero record for ids the battle does not define)."""
        return self.magic.get(mid) or Magic()

    def member_of(self, chara: int):                        # GameState-compatible name
        return self.member_record(chara)

    def member_record(self, chara: int):
        """MEMBER_STATUS of ``chara`` (``GameClass+0x1a180 + chara·0x4c4``): the roster entry,
        else the member of a party actor with that id, else a zero record (kept, so later
        reads see the same object)."""
        if not getattr(self, '_roster_linked', False):      # every actor's own record, by the id
            explicit = set(self.roster)                       # it had before any join (as the
            for x in self.actors.values():                    # harness lays GameClass out: actors
                if x is not None and x.member is not None and x.member_id not in explicit:
                    self.roster[x.member_id] = x.member       # in order, the roster over them)
            self._roster_linked = True
        m = self.roster.get(chara)
        if m is None:
            f = getattr(self, 'member_factory', None)      # a host (sandbox) may build it
            m = self.roster[chara] = (f(chara) if f is not None else None) or Member()
        return m

    #: GetEnemyData indexes its table unchecked; ids below this read a (zero) record when the
    #: model has none, ids outside it are not modelled (the original reads other memory)
    MONSTER_IDS = 512

    def enemy_data(self, mid: int, where: str = 'GetEnemyData'):
        m = self.monsters.get(mid)
        if m is None:
            if not 0 <= mid < self.MONSTER_IDS:
                raise NotImplementedError(f'{where}: GetEnemyData({mid}) outside the monster table')
            m = Monster()
        return m

    def item(self, iid):
        if not 0 <= iid < 0x280:
            return None
        return self.items.get(iid) or Item()

    def rand(self, n):
        return self.rng.rand(n)

    def color(self, i):
        """``GameClass::_color_tbl[i]`` (FADE / PAL ops) — the table ships in the user's
        ``libjniproxy.so`` (:func:`ffd.battle.bsc_exec.load_color_table`, loaded on first
        use).  Without the .so the colour reads as 0 and ``color_missing`` is set: only the
        flash colour words BC+0x54/+0x58 are then wrong (compared by ``ai`` vectors only)."""
        if self.color_table is None:
            from .bsc_exec import load_color_table
            self.color_table = load_color_table() or ()
        if not self.color_table:
            self.color_missing = True
            return 0
        return self.color_table[i] if 0 <= i < len(self.color_table) else 0

    def hook(self, name, *args):
        self.hooks.append((name,) + args)
