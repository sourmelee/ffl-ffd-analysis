"""The event VM's subsystem references — party, item, etc (time / keys / save), map position.

Reference model of ``FieldClass::GetReferenceParty`` fx:121981, ``GetReferenceItem`` fx:122296,
``GetReferenceEtc`` fx:122477 and ``GetReferenceMapPosition`` fx:122593 (GetReference targets
5, 7, 0xb, 0xe; ``docs/formats/events.md`` "Subsystem references").  Arguments are the
reference's (p2, k = type, i = index).  The deeper queries — GameClass party / money / learning
/ Memory / item data, the save and scene-effect state, the map's chip and floor lookups — are
**hooks**: the model records each call and takes its answer from ``World``.  Values that come
from a ``.so`` table (etc type 3, the key-state tables of etc type 4 index 0..2) are refused.

A **position** is packed ``x | y << 8 | layer << 20`` (party type 1 index 0 packs the player's
chara +0xc / +0x10 / +8 so; map-position unpacks it the same way).

HIGH (ARM, ``tools/field_oracle.py`` family ``subref``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


def _u32(v):
    return v & 0xFFFFFFFF


def _s32(v):
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def _s64(v):
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >> 63 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def _cmod(a, b):
    return a - _cdiv(a, b) * b


@dataclass
class World:
    """The state the subsystem references read."""
    player: dict = field(default_factory=dict)   # the player chara's words: 8 layer, 0xc x, 0x10 y, 0x60
    map_id: int = 0                              # FC+0xdc10
    party_ids: list = field(default_factory=lambda: [-1] * 8)   # GameClass::GetPartyMemberID
    control_pos: int = 0                         # GameClass::GetControlMemberPos
    member_num: int = 0                          # GameClass::GetMemberNum
    money: int = 0                               # GameClass::GetMoney
    learned_jobs: set = field(default_factory=set)      # GameClass::IsLearnJob
    learned_magic: set = field(default_factory=set)     # GameClass::IsLearnMagicGlobal
    memory: dict = field(default_factory=dict)          # GameClass::GetMemory
    gc_25348: list = field(default_factory=lambda: [0] * 4)
    items: dict = field(default_factory=dict)    # id → item record bytes (GameClass::GetItemData)
    bag_slot: dict = field(default_factory=dict)  # id → GameClass+0x25340 word (−1 = not held)
    bag_count: dict = field(default_factory=dict)  # id → GameClass+0x25338 word
    field_frames: int = 0                        # FC+4: the script timer (op 0x06), 15 ticks / s
    play_time: int = 0                           # GameClass+0x1a130 (s64, 15 per second)
    story_bank: int = 0                          # GameClass+0x19fe0
    save_code: int = 0                           # GameClass::GetSaveSceneResultCode
    scene_effect: int = 0                        # FieldClass::GetSceneEffectActive
    menu: tuple = None                           # (FC+0xfbd8 widget +0x40, +0x44) or None
    chip: dict = field(default_factory=dict)     # (layer, x, y) → dict(id, event, floor, attr=(w4, w1c, w20, w24))
    prints: int = 0
    hooks: list = field(default_factory=list)


def _bad(w):
    w.prints += 1
    return 0


def get_reference_party(w: World, p2: int, k: int, i: int) -> int:
    """FieldClass::GetReferenceParty."""
    ui = i & 0xFFFFFFFF
    if k == 0:
        return _u32(p2) if i == 0 else _bad(w)
    if k == 1:
        if ui >= 6:
            return _bad(w)
        pl = w.player
        if i == 0:
            return _u32(pl.get(0xc, 0) | pl.get(8, 0) << 20 | pl.get(0x10, 0) << 8)
        if i == 5:
            return _u32(w.map_id)
        return _u32(pl.get({1: 0xc, 2: 0x10, 3: 8, 4: 0x60}[i], 0))
    if k == 2:
        if ui < 5:
            slot = i
        elif i == 5:
            w.hooks.append(('GameClass::GetControlMemberPos',))
            slot = w.control_pos
        elif i == 6:
            w.hooks.append(('GameClass::GetMemberNum',))
            return _u32(w.member_num)
        else:
            return _bad(w)
        w.hooks.append(('GameClass::GetPartyMemberID', slot))
        return _u32(w.party_ids[slot] if 0 <= slot < len(w.party_ids) else 0)
    if k == 3:
        w.hooks.append(('GameClass::GetMoney',))
        return _u32(w.money)
    if k == 4:
        return _u32(w.gc_25348[ui]) if ui < 4 else _bad(w)
    if k == 5:
        w.hooks.append(('GameClass::IsLearnJob', i))
        return int(i in w.learned_jobs)
    if k == 6:
        w.hooks.append(('GameClass::IsLearnMagicGlobal', i))
        return int(i in w.learned_magic)
    if k == 7:
        w.hooks.append(('GameClass::GetMemory', i))
        return _u32(w.memory.get(i, 0))
    return _bad(w)


def get_reference_item(w: World, p2: int, k: int, i: int) -> int:
    """FieldClass::GetReferenceItem (``GetItemData(p2)`` is always called first)."""
    w.hooks.append(('GameClass::GetItemData', p2))
    rec = w.items.get(p2, bytes(0x60))
    ui = i & 0xFFFFFFFF
    if k == 0:
        if i == 0:
            return _u32(p2)
        return 0 if i == 1 else _bad(w)
    if k == 1:
        return rec[0x10]
    if k == 2:
        if i == 2:
            return rec[0x31]
        if i == 1:
            return struct.unpack_from('<I', rec, 0x14)[0]
        if i == 0:
            return rec[0x18]
        return _bad(w)
    if k == 3:
        if _s32(w.bag_slot.get(p2, -1)) != -1:
            return _u32(w.bag_count.get(p2, 0))
        return 0
    if k == 4:
        return rec[0x28 + ui] if ui < 4 else _bad(w)
    if k == 5:
        if 0 <= i <= 8:
            return _u32(struct.unpack_from('<h', rec, 0x38 + 2 * i)[0])
        return _bad(w)
    if k == 6:
        return struct.unpack_from('<I', rec, 0x5c)[0]
    return _bad(w)


def get_reference_etc(w: World, p2: int, k: int, i: int) -> int:
    """FieldClass::GetReferenceEtc."""
    if k == 0:
        f = _s32(w.field_frames)
        t = _s64(w.play_time)
        if i == 0:
            return _u32(f)
        if i == 1:
            return _u32(_cdiv(f, 900))
        if i == 2:
            return _u32(_cmod(_cdiv(f, 15), 60))
        if i == 3:
            return _u32(_cdiv(t, 54000))
        if i in (4, 5):
            q = _cdiv(t, 900 if i == 4 else 15)
            return _u32(_u32(q) - _u32(_cdiv(q, 60)) * 60)
        return 0
    if k == 1:
        return 0
    if k == 2:
        return _u32(w.story_bank)
    if k == 3:
        if (i & 0xFFFFFFFF) < 10:
            raise NotImplementedError('GetReferenceEtc type 3 reads a table of the .so')
        return _bad(w)
    if k == 4:
        if i in (0, 1, 2):
            raise NotImplementedError('GetReferenceEtc type 4 index 0..2 reads the key tables of the .so')
        if i == 3:
            w.hooks.append(('GameClass::GetSaveSceneResultCode',))
            return _u32(w.save_code)
        if i == 4:
            w.hooks.append(('FieldClass::GetSceneEffectActive',))
            return _u32(w.scene_effect)
        if i == 5:
            if w.menu is not None and w.menu[0] == 1 and w.menu[1] >> 16 & 1:
                return w.menu[1] & 0xffff
            return 0xFFFFFFFF
        return _bad(w)
    return _bad(w)


def unpack_position(v: int):
    """(layer, x, y) of a packed position."""
    return (v >> 20) & 0xf, v & 0xff, (v >> 8) & 0xff


def get_reference_map_position(w: World, p2: int, k: int, i: int) -> int:
    """FieldClass::GetReferenceMapPosition (i = a packed position)."""
    if (k & 0xFFFFFFFF) >= 7:
        return _bad(w)
    pos = unpack_position(i & 0xFFFFFFFF)
    c = w.chip.get(pos, {})
    if k == 0:
        w.hooks.append(('FieldClass::GetChipIDOfPosition',) + pos)
        return _u32(c.get('id', 0))
    if k == 1:
        w.hooks.append(('FieldClass::GetAppearEventDataOfPosition',) + pos)
        ev = c.get('event')
        if ev is None:
            return 0xFFFFFFFF
        w.hooks.append(('FieldClass::GetEventID',))
        return _u32(ev)
    if k == 3:
        w.hooks.append(('FieldClass::GetFloorAttributeOfPosition',) + pos)
        return _u32(c.get('floor', 0))
    w.hooks.append(('FieldClass::GetChipAttributeInfoOfPosition',) + pos)
    attr = c.get('attr', (0, 0, 0, 0))
    return _u32(attr[{2: 0, 4: 1, 5: 2, 6: 3}[k]])


SUBREF = {5: get_reference_party, 7: get_reference_item, 0xb: get_reference_etc,
          0xe: get_reference_map_position}
