"""FFL Mobile field charas: their animation records (boot_data §19), motion sets (§20), the
animation ids the field picks, and the frames they draw over a ``chpk.dat`` sheet.

Reference model (spec ``docs/formats/mobile_graphics.md`` §8 "Field charas"; HIGH: the JVM oracle,
``tools/mobile_oracle.py fieldchr``).  Read from the jar (decompile names):

* **§19 = ``class_20.field_1043``**: a TOC of BE s32 offsets (``method_1037(field_1043, k << 2)``,
  the first offset / 4 = the entry count, no emptiness test) to ``class_18`` animation blobs —
  the format of ``bganm`` / ``btlanm`` / ``btlefc`` (``ffd.mobile.anim``).  A field chara's
  record is the chara_set byte ``field_188`` (party members) or byte 40 of a map NPC record;
  ``class_10.method_262`` loads it (``method_832``), binds image slot 0 to the chara's sheet
  (``method_828(0, 27 + sheet slot)``: the ``chpk.dat`` entry + palette of chara_set ``field_186``
  / ``field_187`` or NPC s16 at 43 / byte 45), plays the chara's animation id (``method_833``) at the
  speed ``field_constant[71 + speed class + 2]`` (``method_824``).  So **which cells of a chpk sheet
  make which pose is data, not code**: record 1 is the party template (25 sprites, 53 animations),
  the same template — the same cell for every sprite, the same sprites in every animation — as
  Android ``field_anm.dat`` entry 1 (a 5-column × 6-row grid on both; not transposed).
* **Animation ids** come in fours: id 0, then (pose, direction) = (id − d, d) with
  d = ``(id − 1 > 0 ? id − 1 : 0) % 4`` in int arithmetic (``method_210`` / ``method_211``); directions 0 up, 1 down, 2 left,
  3 right (``field_324``'s steps (0, −1), (0, 1), (−1, 0), (1, 0); diagonal steps face up / down,
  ``field_325``; the turns ``field_326``).
* **§20 = ``class_10.field_438`` (``class_20.field_1047``)**: a 2-byte head (retail ``00 02``, the
  set count; nothing reads it), then 9-byte motion sets:
  bytes 0–4 the base animation per action kind, 5–8 the offset per direction.  Retail: set 0 =
  bases 0, 1, 5, 9, 13 with offsets 0, 1, 2, 3; set 1 = bases 0, 1, 1, 1, 1, no offsets
  (one-pose objects).  An action (chara word 30) maps to a kind by ``field_321``; when an action starts
  (``method_244``) the animation becomes base + ``method_245``: kind 1 (actions 1, 3, 4) the base
  of the chara's own initial animation (word 44) + the set's direction offset, kinds 2 / 3
  (actions 2, 7, 8 / 6) the set's base + direction offset, kind 4 (action 5) base + word 32,
  kind 5 (action 9) word 45 as it is.  Not when chara flag 512 (word 18) is set; action 0
  starts no animation.  The base is kept in word 40 (``method_230`` re-adds the offset).

Frames are drawn by ``ffd.mobile.effects.Picture`` / ``draw_picture`` (``class_18`` state, clock
and ``method_841``, jar-exact).
"""

from __future__ import annotations

import struct
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import anim as AN
from . import effects as E
from .tables import section

SECTION_ANIMS, SECTION_MOTIONS = 19, 20
#: action (chara word 30) -> kind (``class_10.field_321``)
ACTION_KIND = (0, 1, 2, 1, 1, 4, 3, 2, 2, 5)
#: direction -> the two directions a turn reaches (``field_326``)
TURN = ((2, 3), (3, 2), (1, 0), (0, 1))
#: 8 step directions -> (dx, dy) (``field_324``) and -> facing (``field_325``)
STEP = ((0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1))
FACING = (0, 1, 2, 3, 0, 1, 0, 1)
DIRECTIONS = ('up', 'down', 'left', 'right')
#: chara words (``class_10`` int[] charas)
W_SHEET, W_ANIM, W_SPEED, W_FRAME20, W_DIR, W_ACTION, W_ARG, W_SET, W_RECORD = 1, 7, 11, 20, 24, 30, 32, 39, 43
W_INIT, W_FIXED = 44, 45
#: field_constant byte: speed of speed class k is ``const[SPEED_BASE + k]``
SPEED_BASE = 73
#: image slot of chara sheet slot s (``method_828(0, 27 + s)``; ``class_20.field_1033``)
SHEET_SLOT_BASE = 27


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


# ------------------------------------------------------------------- sections ---
def anim_section(boot: bytes) -> bytes:
    """§19 as the jar keeps it (``class_20.field_1043``)."""
    return section(boot, SECTION_ANIMS)


def motion_table(boot: bytes) -> bytes:
    """§20 as the jar keeps it (``class_10.field_438``)."""
    return section(boot, SECTION_MOTIONS)


def record_count(sec: bytes) -> int:
    """Entries of the §19 TOC (the first offset / 4)."""
    return struct.unpack_from('>i', sec, 0)[0] // 4


def record_offset(sec: bytes, k: int) -> int:
    """``method_1037(field_1043, k << 2)``: no range or emptiness test (an empty entry is the
    next entry's blob; an index past the section is the jar's ArrayIndexOutOfBounds)."""
    i = _s32(k << 2)
    if not 0 <= i <= len(sec) - 4:
        raise IndexError(f'section 19 index {i}')
    return struct.unpack_from('>i', sec, i)[0]


def records(sec: bytes) -> List[Tuple[int, int]]:
    """(index, offset) of every non-empty record."""
    n = record_count(sec)
    offs = [record_offset(sec, k) for k in range(n)] + [len(sec)]
    return [(k, offs[k]) for k in range(n) if offs[k + 1] - offs[k] > 0]


def parse_record(sec: bytes, k: int) -> AN.Anim:
    return AN.parse_anim(sec, record_offset(sec, k))


def motion_sets(table: bytes) -> List[Tuple[Tuple[int, ...], Tuple[int, ...]]]:
    """(bases by kind 0..4, offsets by direction 0..3) of each 9-byte set after the 2-byte head."""
    out = []
    for p in range(2, len(table) - 8, 9):
        out.append((tuple(table[p:p + 5]), tuple(table[p + 5:p + 9])))
    return out


# ------------------------------------------------------------------ animation ids ---
def direction(anim: int) -> int:
    """``class_10.method_210``: ``(anim − 1 > 0 ? anim − 1 : 0) % 4`` (int arithmetic: the
    minimum int wraps to the maximum, direction 3)."""
    d = _s32(_s32(anim) - 1)
    return (d if d > 0 else 0) % 4


def pose(anim: int) -> int:
    """``class_10.method_211``: the animation id of the pose's first direction."""
    return _s32(_s32(anim) - direction(anim))


def anim_of(pose_id: int, d: int) -> int:
    return _s32(pose_id + d)


def _table(table: bytes, i: int) -> int:
    if not 0 <= i < len(table):
        raise IndexError(f'motion table index {i}')
    return table[i]


def direction_offset(ch: Sequence[int], table: bytes) -> int:
    """``class_10.method_245(chara)``: the animation offset of the chara's direction."""
    if not 0 <= ch[W_ACTION] < len(ACTION_KIND):
        raise IndexError(f'action {ch[W_ACTION]}')            # field_321[action]
    kind = ACTION_KIND[ch[W_ACTION]]
    if kind in (1, 2, 3):
        return _table(table, _s32(_s32(2 + _s32(ch[W_SET] * 9) + 5) + ch[W_DIR]))
    if kind == 4:
        return ch[W_ARG]
    return 0                                                    # kinds 0 and 5


def action_base(ch: Sequence[int], table: bytes) -> int:
    """The base ``method_244`` adds the direction offset to, for an action other than 0."""
    kind = ACTION_KIND[ch[W_ACTION]]
    if kind == 1:
        return _s32(ch[W_INIT] - direction(ch[W_INIT]))
    if kind in (2, 3, 4):
        return _table(table, _s32(2 + _s32(ch[W_SET] * 9) + kind))
    if kind == 5:
        return ch[W_FIXED]
    return 0                                     # kind 0 = action 0, which starts no animation


def action_anim(ch: Sequence[int], table: bytes) -> int:
    """The animation id a chara plays after ``method_244`` started its action (word 30 ≠ 0)."""
    return _s32(action_base(ch, table) + direction_offset(ch, table))


# ------------------------------------------------------------------- pictures ---
def picture(sec: bytes, k: int, slot: int, anim: Optional[int] = None, speed: Optional[int] = None
            ) -> E.Picture:
    """``method_262``'s class_18: record *k* loaded, image slot 0 → *slot*, then the animation and
    speed (``method_833``, ``method_824``)."""
    p = E.Picture()
    p.load(sec, record_offset(sec, k), source=('field', k))
    p.bind(0, slot)
    if anim is not None:
        p.play(anim)
    if speed is not None:
        p.speed = speed
    return p


def chara_picture(sec: bytes, ch: Sequence[int], const: bytes) -> E.Picture:
    """``class_10.method_262(chara)``: record ``ch[43]`` of §19 *sec*, image slot 0 → sheet slot
    ``27 + ch[1]``, animation ``ch[7]``, speed ``const[73 + ch[11]]`` (*const* = field_constant)."""
    i = _s32(SPEED_BASE + ch[W_SPEED])
    if not 0 <= i < len(const):
        raise IndexError(f'field_constant index {i}')
    return picture(sec, ch[W_RECORD], _s32(SHEET_SLOT_BASE + ch[W_SHEET]), ch[W_ANIM], const[i])


def draw(p: E.Picture, images: Callable[[int], object], x: int, y: int, alpha: int = 255,
         size=(240, 320), background=(255, 255, 255)) -> E.Canvas:
    """The picture drawn at (x, y) (``field_850`` / ``field_851``) with *alpha*
    (``method_825``) on a fresh canvas."""
    cv = E.Canvas(size[0], size[1], background)
    p.x, p.y, p.alpha = x, y, alpha
    E.draw_picture(cv, p, images)
    return cv


# ------------------------------------------------------------------ the census ---
def chara_set_users(chara_set: bytes) -> List[dict]:
    """Party members: (record, chpk entry, palette) from chara_set ``field_188`` / ``field_186`` /
    ``field_187``."""
    from ffd.characters.parser import parse_chara_set_mobile
    out = []
    for r in parse_chara_set_mobile(chara_set):
        rec = r['f188'] - 256 if r['f188'] & 0x80 else r['f188']
        pal = r['f187'] - 256 if r['f187'] & 0x80 else r['f187']
        out.append({'kind': 'member', 'id': r['id'], 'record': rec, 'sheet': r['f186'],
                    'palette': pal, 'set': None, 'anim': None})
    return out


def npc_users(maps: Dict[int, dict]) -> List[dict]:
    """Map NPCs: record byte 40, initial animation 41, fixed animation 42, chpk entry s16 @43,
    palette 45, speed class 49, motion set 57 (``class_10`` map loader)."""
    out = []
    for mid, m in sorted(maps.items()):
        for i, npc in enumerate(m['npcs']):
            b = npc['record']
            out.append({'kind': 'npc', 'map': mid, 'id': i, 'record': b[40], 'anim': b[41],
                        'fixed': b[42], 'sheet': struct.unpack_from('>h', b, 43)[0],
                        'palette': b[45], 'speed': b[49], 'set': b[57]})
    return out


# -------------------------------------------------------------- Mobile vs Android ---
def compare_android(mob: AN.Anim, ad) -> dict:
    """Mobile record vs the Android ``field_anm.dat`` entry of the same index
    (``ffd.effects.anime.AnimeData``): sprite and animation counts, and per animation whether
    the frames use the same sprites in the same order with Android durations twice the Mobile
    ones (30 vs 15 fps)."""
    out = {'sprites': (len(mob.sprites), ad.n_sprites), 'anims': (len(mob.anims), ad.n_anims),
           'same_sprites': 0, 'double_time': 0, 'compared': 0}
    for a in range(min(len(mob.anims), ad.n_anims)):
        nk, fk, _nl, _fl = ad.anim(a)
        akeys = []
        for k in range(nk):
            dur, np_, first = ad._u(4, 8, fk + k, '<hhi')
            akeys.append((dur, [ad._u(5, 20, first + p, '<h')[0] for p in range(max(0, np_))]))
        mkeys = [(f.duration, [p.sprite for p in f.parts if p.kind == 0]) for f in mob.anims[a].frames]
        out['compared'] += 1
        if [s for _d, s in mkeys] == [s for _d, s in akeys]:
            out['same_sprites'] += 1
            if all(da == 2 * dm for (dm, _s), (da, _t) in zip(mkeys, akeys)):
                out['double_time'] += 1
    return out


# ----------------------------------------------------------------- record writer ---
def build_record(sprites: Sequence[Tuple[int, int, int, int]], anims: Sequence[dict],
                 image_ids: Sequence[int] = (0,)) -> bytes:
    """A ``class_18`` blob from sprites ``(x, y, w, h[, slot])`` and animations ``{'loop':
    (from, to), 'frames': [(duration, [part, ...]), ...]}``; a part is ``('s', sprite, x, y,
    attr, alpha)`` or ``('f', x, y, w, h, r, g, b)``.  Positions use the shortest encoding."""
    n_img = len(image_ids)
    img = bytes([n_img, 1]) + b''.join(struct.pack('>h', i) for i in image_ids)
    spr = bytes([len(sprites)]) + b''.join(
        bytes(s[:4]) + (bytes([s[4] if len(s) > 4 else 0]) if n_img > 1 else b'') for s in sprites)
    blobs = []
    for an in anims:
        frames = []
        for dur, parts in an['frames']:
            fb = bytearray([dur, len(parts)])
            for pt in parts:
                if pt[0] == 'f':
                    _k, x, y, w, h, r, g, b = pt
                    fb += bytes([1]) + struct.pack('>hh', x, y) + bytes([w, h, r, g, b])
                    continue
                _k, s, x, y, attr, alpha = pt
                fl, tail = 0, b''
                if x % 8 == 0 and -128 <= x >> 3 <= 127 and x:
                    fl |= 0x08; xb = struct.pack('>b', x >> 3)
                elif -128 <= x <= 127:
                    fl |= 0x80; xb = struct.pack('>b', x)
                else:
                    xb = struct.pack('>h', x)
                if y % 8 == 0 and -128 <= y >> 3 <= 127 and y:
                    fl |= 0x04; yb = struct.pack('>b', y >> 3)
                elif -128 <= y <= 127:
                    fl |= 0x40; yb = struct.pack('>b', y)
                else:
                    yb = struct.pack('>h', y)
                if attr:
                    fl |= 0x20; tail += bytes([attr])
                if alpha != 255:
                    fl |= 0x10; tail += bytes([alpha])
                fb += bytes([fl, s]) + xb + yb + tail
            frames.append(bytes(fb))
        lo, hi = an.get('loop', (0, 0))
        head = 3 + 2 * len(frames)
        offs, pos = [], head
        for f in frames:
            offs.append(pos)
            pos += len(f)
        blobs.append(bytes([len(frames), lo, hi]) + b''.join(struct.pack('>h', o) for o in offs)
                     + b''.join(frames))
    anm = bytearray([len(blobs)])
    pos = 1 + 2 * len(blobs)
    table, body = b'', b''
    for b in blobs:
        table += struct.pack('>h', pos)
        pos += len(b)
        body += b
    anm += table + body
    o_img = 6
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return struct.pack('>hhh', o_img, o_spr, o_anm) + img + spr + bytes(anm)


def build_section(blobs: Sequence[bytes]) -> bytes:
    """A §19-shaped TOC (BE s32 offsets) over *blobs*."""
    n = len(blobs)
    pos = 4 * (n + 1)
    head, body = b'', b''
    for b in blobs:
        head += struct.pack('>i', pos)
        pos += len(b)
        body += b
    head += struct.pack('>i', pos)
    return head + body
