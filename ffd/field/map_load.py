"""Entering a map: ``UpdateMode`` → ``InitInit``, then ``ModeInit`` → ``LoadMap``.

Reference model of the original Android routines (``fx:N`` = line of the decompile;
spec ``docs/formats/events.md`` "Map load and reload" and ``contract_battle_handover.md``
step 9):

* ``FieldClass::UpdateMode`` fx:99520 — entering an init mode (0x1000x) from another family
  runs ``InitInit`` fx:99564 (presentation reset: image slots, fog / oblique / zoom, select /
  sentence / effect / shake state);
* ``FieldClass::ModeInit`` fx:99775 — the four init modes differ only in which variables and
  flags they clear and in the ``resume`` trigger; all load the map named by the map-change
  words FieldClass+0xc50..+0xc64 (``SetMapChange`` fx:97382);
* ``FieldClass::LoadMap`` fx:98911 — the *reload* flag (+0xc64, set by ``SetMapChange``'s
  7th argument: only the battle return, mode 0x10003) keeps the charas, the player, the map
  name flag and the four header overrides; everything of the event system is rebuilt.

The heavy resource work (map header, chip attributes, chara images, scroll, animation) is
recorded as hooks.  HIGH (ARM, ``tools/event_oracle.py`` family ``reload``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM
from . import scheduler as S

INIT_SELECT, INIT_LOAD, INIT_CONTINUE, INIT_RELOAD = 0x10000, 0x10001, 0x10002, 0x10003
MAP_CHANGE = 0xc50                  # map, layer, x, y, dir, reload
CUR_MAP, RELOAD_MAP = 0xdc10, 0xdc14
SCENARIO = 0xe464
GC_STORY, GC_STORY_LOADED, GC_STORY_MAX = 0x19fe0, 0x19fe8, 0x19fe4
#: (field, header copy) pairs LoadMap restores unless reloading: map-name flag (bytes),
#: current BGM, battle BGM, encounter ratio
RESTORED = ((0x5b1, 0x5b2, 1), (0xdc58, 0xdc5c, 4), (0xae8, 0xaec, 4), (0xad0, 0xad4, 4))
DEFAULT_POS = 0xdc48                # layer, x, y, dir of the map header
CHIP_ATTR = (0xdab0, 0xdac0)


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _bw(b, o):
    return struct.unpack_from('>h', b, o)[0]


# ------------------------------------------------------------------ flags / variables ----
def _clear(m, kind, bank):
    """InitFlags(bank) / InitVariables(bank) on the current page."""
    if kind == 'flag':
        base, stride = VM.FLAG_BASE[bank]
        n = {0: 128, 1: 512, 2: 96, 3: 512, 4: 32}[bank]
        for k in range(n // 32):
            m.w32(base + m.page() * stride + 4 * k, 0)
    else:
        base, stride = VM.VAR_BASE[bank]
        n = {0: 128, 1: 80, 2: 32, 3: 24, 4: 8}[bank]
        for k in range(n):
            m.w32(base + m.page() * stride + 4 * k, 0)


#: what each init mode clears (on each of the 6 pages; banks 0 / 2 are not paged)
CLEARS = {INIT_SELECT: (('flag', 2), ('var', 3), ('var', 2)),
          INIT_LOAD: (('flag', 0), ('var', 0), ('var', 2)),
          INIT_CONTINUE: (('flag', 0), ('var', 0), ('var', 2)),
          INIT_RELOAD: (('var', 2),)}


def init_flags_and_variables(m, mode):
    page = m.r32(VM.PAGE_REG)
    for p in range(6):
        m.w32(VM.PAGE_REG, p)
        for kind, bank in CLEARS[mode]:
            _clear(m, kind, bank)
    m.w32(VM.PAGE_REG, page)


# ------------------------------------------------------------------ InitInit ----
def init_init(m, const, hooks, color):
    """InitInit's own writes (its callees are hooks)."""
    hooks.append(('FieldClass::ReleaseProcess',))
    for k in range(64):
        m.w32(0x9a78 + 12 * k, 0xffffffff)
        a = S.CHARAS + k * S.CHARA_SIZE
        m.w32(a + 4, 0xffffffff)
        m.w32(a + S.CH_FLAGS, m.r32(a + S.CH_FLAGS) & 0xffff7fff)
    for k in range(16):
        off = 0xb24 + 0x10 * k
        if _s32(m.r32(off)) > 0:
            m.w32(off, 0)
    for off in range(0xf8c4, 0xf8cc, 4):
        m.w32(off, 0)
    m.w32(0xf8c0, 0x43c10000)
    m.w32(0xf8ac, 0x43c10000)
    m.w32(0xf9d0, color(const[0xa5], const[0xa6], const[0xa7], 0xff))
    for off in range(0xf9d4, 0xfa28, 4):
        m.w32(off, 0)
    m.w32(0xfa00, const[0x9c])
    m.w32(0xfa14, _bw(const, 0xa3))
    for name in ('InitMiniMap', 'InitFar', 'InitBGLayerAnime', 'InitScrollInfo', 'InitScreenFilter'):
        hooks.append(('FieldClass::' + name,))
    m.fc[0x5b0] = 0
    for off in range(0x340, 0x380, 4):
        m.w32(off, 0)
    m.w32(0x34c, 6)
    for name in ('InitSelectInfo', 'InitSentence', 'InitSentenceInfo', 'InitEffect', 'InitShakeInfo',
                 'LoadShadow'):
        hooks.append(('FieldClass::' + name,))


def update_mode(m, const, hooks, color):
    """UpdateMode: c18 ← c20, c28 ← c2c; entering the init family runs InitInit."""
    old, new = m.r32(0xc18), m.r32(0xc20)
    m.prints += 2
    m.w32(0xc24, 0)
    m.w32(0xc1c, old)
    m.w32(0xc18, new)
    m.w32(0xc28, m.r32(0xc2c))
    if (new ^ old) > 0xffff:
        fam = ((new - 0x10000) & 0xFFFFFFFF) >> 16
        m.w32(0xc38, 0); m.w32(0xc3c, 0)
        if fam == 0:
            init_init(m, const, hooks, color)
        elif fam == 2:
            VM.set_variable(m, 0, const[0x28], new & 0xffff)
        if new >> 16 == 1:
            m.w32(0xc30, 0); m.w32(0xc34, 0)


# ------------------------------------------------------------------ LoadMap ----
def _chara_of(m, eid):
    for k in range(S.N_CHARAS):
        a = S.CHARAS + k * S.CHARA_SIZE
        if _s32(m.r32(a)) == eid:
            return a
    return None


class Loaded:
    """What LoadMap builds: the event list (map events, then the commons) and the fresh
    scheduler tables (all stacks empty, all waits clear, the trigger queue empty)."""

    def __init__(self, events, n_map):
        self.events, self.n_map = events, n_map


def parse_map_events(buf: bytes, edo: int):
    """LoadEventData on the map buffer: count byte at edo+4, then per event a 0x3f-byte
    header, a big-endian script count and the length-prefixed scripts."""
    n = buf[edo + 4]
    off = edo + 5
    out = []
    for _ in range(n):
        header = buf[off:off + 0x3f] + b'\0'
        cnt = struct.unpack_from('>H', buf, off + 0x3f)[0]
        off += 0x41
        scripts = []
        for _ in range(cnt):
            ln = buf[off]
            scripts.append(buf[off + 1:off + 1 + ln])
            off += ln + 1
        out.append(S.Event(header, scripts))
    return out


def load_map(m, gc: dict, const, mapid, layer, x, y, d, reload: bool, *, read_map, commons,
             control_pos, player, hooks) -> Loaded | None:
    """LoadMap.  ``read_map(id)`` = GameClass::ReadBuffPackAndHeaderMap (bytes or None);
    ``commons`` = the common events (kept loaded); ``player`` = the player chara offset."""
    m.prints += 3
    if not _bw(const, 0x89) <= mapid <= _bw(const, 0x8b):
        return None
    if _s32(m.r32(SCENARIO)) != _s32(gc.get(GC_STORY_LOADED, 0)):
        m.prints += 1
        gc[GC_STORY] = m.r32(SCENARIO)
        hooks.append(('GameClass::LoadStoryGameData',))
    top = max(_s32(gc.get(GC_STORY, 0)), _s32(gc.get(GC_STORY_LOADED, 0)))
    gc[GC_STORY_MAX] = max(_s32(gc.get(GC_STORY_MAX, 0)), top) & 0xFFFFFFFF
    m.w32(CUR_MAP, mapid)
    buf = read_map(mapid)
    hooks.append(('GameClass::ReadBuffPackAndHeaderMap', mapid))
    if buf is None:
        return None
    edo = struct.unpack_from('>i', buf, 0)[0]
    hooks.append(('FieldClass::LoadMapInfo',))
    if not reload:
        for field, copy, size in RESTORED:
            if size == 1:
                m.fc[field] = m.fc[copy]
            else:
                m.w32(field, m.r32(copy))
        hooks.append(('FieldClass::InitChara',))
        if layer == -1:
            layer, x, y, d = (_s32(m.r32(DEFAULT_POS + 4 * k)) for k in range(4))
        hooks.append(('FieldClass::InitPlayer', layer, x, y, d))
        m.w32(0x9d78, m.r32(player + 0x50))
    hooks.append(('FieldClass::InitScroll',))
    n_attr = sum(1 for off in CHIP_ATTR if _s32(m.r32(off)) != -1)
    hooks.append(('GameClass::CreateDataBuffer',))
    if n_attr:
        hooks.append(('FieldClass::LoadChipAttribute', 0, _s32(m.r32(0xdab0))))
        if n_attr == 2:
            hooks.append(('FieldClass::LoadChipAttribute', 1, _s32(m.r32(0xdac0))))
    m.prints += 5
    events = parse_map_events(buf, edo)
    n_map = len(events)
    m.w32(0xf3d8, n_map)
    m.prints += 1 + 3 * n_map
    for e in events:
        if e.type == 0:
            if reload:                         # the kept chara of this id (NULL if none)
                a = _chara_of(m, e.id)
                hooks.append(('FieldClass::LoadCharaImage', None if a is None else e.id,
                              _bw(e.header, 0x2b), e.header[0x2d]))
            else:
                hooks.append(('FieldClass::InitEventDataOfChara', e.id))
    hooks.append(('FieldClass::SetControlMember', control_pos))
    hooks.append(('FieldClass::SetPaletteChange', -1, 0xff, 0, 1))
    for k in range(33):
        m.w32(S.TRIG_COUNT + 4 * k, 0)
    loaded = Loaded(events + list(commons), n_map)
    obs = m.r32(S.OBSERVE)
    for e in loaded.events:
        for bit, off in enumerate((9, 0xe, 0x13, 0x1c, 0x1f, 0x22)):
            if e.header[off]:
                obs |= 1 << bit
    m.w32(S.OBSERVE, obs)
    m.w32(0xfbd0, 0)
    m.fc[0xfc23] = 0
    m.w32(S.SPECIAL5, 0); m.w32(S.SPECIAL7, 0)
    return loaded


def mode_init(m, gc: dict, const, *, read_map, commons, control_pos, player, hooks):
    """ModeInit for the current mode (FieldClass+0xc18).  Returns the Loaded map or None
    (not loaded: out of the story-map range, or no file)."""
    mode = m.r32(0xc18)
    hooks.append(('FieldClass::ReleaseScriptButton',))
    loaded = None
    if mode in CLEARS:
        init_flags_and_variables(m, mode)
        args = [_s32(m.r32(MAP_CHANGE + 4 * k)) for k in range(5)]
        reload = m.r32(MAP_CHANGE + 20) == 1
        loaded = load_map(m, gc, const, *args, reload, read_map=read_map, commons=commons,
                          control_pos=control_pos, player=player, hooks=hooks)
        if mode == INIT_CONTINUE:              # AddTrigger(resume) after the load
            n = _s32(m.r32(S.TRIG_COUNT))
            if n < S.TRIG_MAX:
                m.w32(S.TRIG_COUNT, n + 1)
                m.w32(S.TRIG_BASE + 8 * n, 0x1f)
                m.w32(S.TRIG_BASE + 8 * n + 4, 0)
            else:
                m.prints += 1
    m.fc[0xfc22] = 0
    VM.set_variable(m, 0, const[0x27], mode & 0xffff)
    for off in range(0x1c, 0x40, 4):          # InitFadeInfo
        m.w32(off, 0)
    hooks.append(('SoundCtrlClass::BGMFadeInit',))
    m.w32(RELOAD_MAP, 0xffffffff)
    hooks.append(('FieldClass::ResetSystemMenuButtonState', 5))
    m.prints += 3
    m.w32(0xc2c, 0)
    m.w32(0xc20, 0x20000)
    return loaded
