"""FFSeraph native saves (``*.ffsave``), format 1: independent reader and writer.

Specification: FFSeraph ``docs/NATIVE_SAVES.md`` and ``src/native_save.cpp``.
This is a separate save type from the original
Android ``save.bin`` (``android_save.py`` / ``save_edit.py``); neither claims
to be the other.

* ``decode(raw)`` -> JSON-able dict, ``encode(d, base)`` -> bytes.
  ``encode(decode(raw), raw) == raw`` for every valid file (lossless; unknown
  optional chunks are kept byte for byte).
* Everything the engine refuses is refused here first: bad magic, length,
  checksum, future versions, unknown *required* chunks, out-of-range values.
* Editing is validated against the file it came from (``base``). Editable:
  gil, quantities of items already in a bag, current HP/MP (0..max), member
  names, party groups, flags / variables (advanced), map and position (the
  engine re-checks the map on load). Values the engine derives (level, max
  HP/MP, job stats) or owns (RNG, profiles, fingerprints) are read-only.
* ``dump_lines(d)`` prints the same canonical lines as FFSeraph
  ``tools/ffsave_dump.cpp`` for cross-checking the two readers.
* Required ``SUSP`` data describes a bounded session continuation. Persistent
  chunks are its anchor. Sessions are inspected/round-tripped read-only;
  FFSeraph alone executes and verifies the runtime endpoint.
"""
from __future__ import annotations

import copy
import re
import struct
from pathlib import Path

from .save_edit import SaveEditError, write_edited_file

MAGIC = b'FFSV'
FORMAT = 1
HEADER = 32
MAX_FILE = 4 * 1024 * 1024
MEMBER_SIZE = 0x4c4
REQUIRED = 1
CHUNKS = ('META', 'BANK', 'BAGS', 'GILS', 'PRTY', 'MEMB', 'NAME', 'PERS', 'WRLD', 'RAND', 'PROF')
ADDITIONAL_CHUNKS = {'MPNM': 0, 'MOVE': REQUIRED, 'SUSP': REQUIRED, 'ENTR': REQUIRED, 'ACTR': REQUIRED, 'BAG3': REQUIRED}
POSITION_FIELDS = ('map', 'layer', 'x', 'y', 'direction', 'facing')
CONFIG_NAMES = ('active', 'battle_speed', 'message_speed', 'command_memory', 'bgm_volume', 'se_volume',
                'movement', 'cursor', 'fixed_screen', 'soundtrack')
NAME_MAX = 47
# MEMBER_STATUS offsets (little-endian image; FFSeraph battle_state.h views).
MEMBER_FIELDS = {'job': (0x34, '<B'), 'exp': (0x38, '<i'), 'bonus_hp': (0x3c, '<h'), 'bonus_mp': (0x3e, '<h'),
                 'jp': (0xc0, '<B'), 'hp': (0x118, '<i'), 'mp': (0x11c, '<i'), 'status': (0x120, '<I'),
                 'max_hp': (0x1f0, '<i'), 'max_mp': (0x1f4, '<i'), 'ability_cells': (0x302, '<h')}
MEMBER_EDITABLE = {'hp', 'mp'}
SESSION_KEYS = 0x007f0e80 | 0x3f000000  # retail controls and desktop menu/movement flags
_ARTWORK_STEM = re.compile(r'(?:fldchr|mc|feimg|mon|btlbg|sysimg|efcimg)[0-9][0-9_]*_[0-9_]*')


class FFSeraphSaveError(SaveEditError):
    """Invalid, damaged or unsupported FFSeraph native save, or a refused edit."""


def _fnv64(parts) -> int:
    h = 14695981039346656037
    for p in parts:
        for b in p:
            h = ((h ^ b) * 1099511628211) & 0xffffffffffffffff
    return h


def fnv64(*parts: bytes) -> int:
    return _fnv64(parts)


def replay_data_fingerprint(root) -> int:
    """FFSeraph's storyReplayDataFingerprint for an extracted game data folder."""
    root = Path(root)
    if not root.is_dir():
        raise FFSeraphSaveError('Select an extracted FFSeraph game data folder')
    files = []
    for path in root.rglob('*'):
        relative = path.relative_to(root)
        if relative.suffix == '.png':
            continue
        if len(relative.parts) == 1 and (
                relative.name == 'sysanm.dat'
                or relative.suffix == '.dat' and _ARTWORK_STEM.fullmatch(relative.stem)):
            continue
        if path.is_file():
            files.append(relative)
    _req(files, 'No game data found in this folder')

    def parts():
        for relative in sorted(files, key=lambda p: p.parts):
            path = root / relative
            name = relative.as_posix().encode('utf-8')
            with path.open('rb') as stream:
                size = path.stat().st_size
                yield struct.pack('<Q', len(name))
                yield name
                yield struct.pack('<Q', size)
                read = 0
                for chunk in iter(lambda: stream.read(65536), b''):
                    read += len(chunk)
                    yield chunk
                _req(size == read, f'Game data changed while checking {relative}')

    return _fnv64(parts())


def _req(ok, why):
    if not ok:
        raise FFSeraphSaveError(why)


class _In:
    def __init__(self, data: bytes):
        self.d, self.at = data, 0

    def take(self, n):
        _req(n <= len(self.d) - self.at, 'Save chunk is truncated')
        v = self.d[self.at:self.at + n]
        self.at += n
        return v

    def u8(self): return self.take(1)[0]
    def u16(self): return struct.unpack('<H', self.take(2))[0]
    def u32(self): return struct.unpack('<I', self.take(4))[0]
    def i32(self): return struct.unpack('<i', self.take(4))[0]
    def u64(self): return struct.unpack('<Q', self.take(8))[0]
    def words(self, n, signed=False): return list(struct.unpack(('<%di' if signed else '<%dI') % n, self.take(4 * n)))

    def text(self, limit):
        n = self.u16()
        _req(n <= limit, 'Save text is too long')
        return self.take(n).decode('utf-8', 'surrogateescape')

    def end(self):
        _req(self.at == len(self.d), 'Save chunk has unexpected data')


class _Out:
    def __init__(self):
        self.b = bytearray()

    def u8(self, v): self.b += struct.pack('<B', v)
    def u16(self, v): self.b += struct.pack('<H', v)
    def u32(self, v): self.b += struct.pack('<I', v)
    def i32(self, v): self.b += struct.pack('<i', v)
    def u64(self, v): self.b += struct.pack('<Q', v)
    def words(self, a, signed=False): self.b += struct.pack(('<%di' if signed else '<%dI') % len(a), *a)

    def text(self, s, limit):
        raw = s.encode('utf-8', 'surrogateescape')
        _req(len(raw) <= limit, 'Save text is too long')
        self.u16(len(raw))
        self.b += raw


def _pages(i, n, per, signed=False):
    return [i.words(per, signed) for _ in range(n)]


def _fixed_hex(h, n):
    b = bytes.fromhex(h)
    _req(len(b) == n, 'Hex field has the wrong length')
    return b


def _session_words(payload: str) -> list:
    """std::quoted uses double quotes; unquoted apostrophes/backslashes are literal."""
    words, at = [], 0
    while at < len(payload):
        if payload[at] in ' \t\r\n\f\v':
            at += 1
            continue
        if payload[at] != '"':
            end = at
            while end < len(payload) and payload[end] not in ' \t\r\n\f\v':
                end += 1
            words.append(payload[at:end]); at = end
            continue
        at += 1
        value = []
        while at < len(payload) and payload[at] != '"':
            if payload[at] == '\\':
                at += 1
                _req(at < len(payload), 'Truncated session escape')
            value.append(payload[at]); at += 1
        _req(at < len(payload), 'Unclosed session quotation')
        words.append(''.join(value)); at += 1
    return words


def decode_session(payload: str) -> dict:
    """Inspect a bounded FFSeraph continuation; only its engine can verify the endpoint.

    Persistent chunks describe the anchor. This is not a direct runtime snapshot.
    Tokenization preserves std::quoted's printable ASCII names and escapes.
    """
    try:
        _req(payload.isascii(), 'Session payload must be ASCII')
        words = _session_words(payload)
        _req(len(words) >= 10 and words[:2] == ['FFSERAPH_SESSION', '1'], 'Unsupported session continuation')
        runtime = words[2]
        _req(re.fullmatch(r'0\.1\.[1-9][0-9]{1,2}', runtime) is not None, 'Invalid session runtime')
        layout, state, frame, mid, formation, background, count = map(int, words[3:10])
        _req(0 <= layout < 2**64 and 0 <= state < 2**64 and 0 <= frame < 2**32, 'Invalid session endpoint')
        _req(0 <= mid <= 9999 and -1 <= formation <= 32767 and 0 <= background <= 255, 'Invalid session location')
        _req(0 <= count <= 12000 and len(words) == 10 + 6 * count, 'Session input count is invalid')
        actions = ticks = 0
        booleans = {12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 26, 27, 28, 29}
        empty = {2, 4, 5, 6, 7, 8, 9, 10, 11}
        for at in range(10, len(words), 6):
            kind, repeat, keys, confirm, amount = map(int, words[at:at + 5])
            text = words[at + 5]
            _req(0 <= kind <= 29 and 1 <= repeat <= 12000 - actions, 'Unknown or unbounded session input')
            _req(0 <= keys < 2**32 and not keys & ~SESSION_KEYS, 'Invalid session keys')
            _req(confirm in (0, 1) and -2**31 <= amount < 2**31, 'Invalid session input value')
            _req(len(text) <= 6 and all(33 <= ord(c) < 127 for c in text), 'Invalid session name')
            if kind == 0:
                _req(not text and amount == 0, 'Invalid session tick')
                ticks += repeat
            else:
                _req(repeat == 1 and keys == 0 and confirm == 0, 'Invalid session edit')
            if kind == 25:
                _req(not text and 0 <= amount < 256, 'Invalid session script button')
            elif kind == 24:
                _req(not text and 0 <= amount and amount >> 16 <= 8 and (amount & 0xffff) >> 1 < 640, 'Invalid session pointer')
            elif kind in booleans:
                _req(not text and amount in (0, 1), 'Invalid session preference')
            elif kind == 14:
                _req(not text and amount in (1, 2), 'Invalid session acknowledgement')
            elif kind == 3:
                _req(not text and -10000 <= amount <= 10000, 'Invalid session scroll')
            else:
                _req(amount == 0, 'Invalid session amount')
            if kind in empty:
                _req(not text, 'Invalid session restore')
            actions += repeat
    except FFSeraphSaveError:
        raise
    except ValueError as exc:
        raise FFSeraphSaveError('Malformed session continuation') from exc
    return dict(payload=payload, runtime=runtime, layout=layout, state=state, frame=frame,
                map=mid, formation=formation, background=background, inputs=count, actions=actions, ticks=ticks)


# ------------------------------------------------------------------ chunks
def _dec_chunk(cid, data, d):
    i = _In(data)
    if cid == 'META':
        kind, reserved8, reserved16 = i.u8(), i.u8(), i.u16()
        _req(kind <= 1, 'Save type is unknown')
        m = {'kind': ('normal', 'quick')[kind], 'engine': i.text(64), 'game_data': i.u64(), 'artwork': i.u64(),
             'saved_at': i.u64(), 'frames': i.u32()}
        if reserved8 or reserved16:
            m['_reserved'] = [reserved8, reserved16]
        for k in POSITION_FIELDS:
            m[k] = i.i32()
        m['debug_profile'] = i.u32()
        m['leader'] = i.text(NAME_MAX)
        _req(all(32 <= ord(c) < 127 for c in m['engine']), 'Save engine version is invalid')
        d['meta'] = m
    elif cid == 'BANK':
        b = {k: i.i32() for k in ('base_page', 'page', 'story', 'language', 'message_bank')}
        b['flags1'] = _pages(i, 6, 16); b['flags2'] = i.words(3); b['flags3'] = _pages(i, 6, 16)
        b['flags4'] = i.words(6); b['flags5'] = i.u32()
        b['vars1'] = _pages(i, 6, 80, True); b['vars3'] = i.words(24, True); b['vars4'] = _pages(i, 6, 8, True)
        d['bank'] = b
    elif cid == 'BAGS':
        d['bags'] = {'active': i.u32(), 'counts': _pages(i, 3, 640, True), 'slots': _pages(i, 3, 640, True)}
    elif cid == 'GILS':
        d['gil'] = {'side': i.u32(), 'wallets': i.words(2, True)}
    elif cid == 'PRTY':
        d['party'] = {'active': i.u32(), 'groups': _pages(i, 3, 8, True)}
    elif cid == 'MEMB':
        n = i.u32()
        _req(n <= 24, 'Save has too many member records')
        ms = []
        for _ in range(n):
            mid = i.i32()
            _req(i.u32() == MEMBER_SIZE, 'Save member record size is unsupported')
            ms.append({'id': mid, 'image': i.take(MEMBER_SIZE).hex()})
        d['members'] = ms
    elif cid == 'NAME':
        n = i.u32()
        _req(n <= 64, 'Save has too many names')
        d['names'] = [i.text(NAME_MAX) for _ in range(n)]
    elif cid == 'PERS':
        p = {'learned_jobs': i.u32(), 'config': dict(zip(CONFIG_NAMES, i.words(10, True)))}
        p['shared_abilities'] = [i.take(16).hex() for _ in range(2)]
        p['shared_magic'] = [i.take(32).hex() for _ in range(2)]
        p['bag_side'] = i.u32(); p['recollect'] = i.words(5, True)
        p['rates'] = dict(zip(('experience', 'gil', 'ap'), i.words(3, True)))
        d['pers'] = p
    elif cid == 'WRLD':
        has = i.u8(); dg = i.words(4, True)
        _req(has <= 1, 'Save dungeon marker is invalid')
        d['world'] = {'dungeon': dg if has else None, 'dungeon_raw': dg, 'mini_map': i.words(3, True)}
    elif cid == 'RAND':
        d['random'] = {'index': i.u32(), 'state': i.take(624 * 4).hex(), 'draws': i.u32(), 'battle_draws': i.u64()}
    elif cid == 'MPNM':
        d['meta']['map_name_id'] = i.i32()
    elif cid == 'MOVE':
        _req(len(data) != 577, 'This recovery save uses an older FFSeraph development format')
        d['map_entry'] = {
            'request': i.words(6, True), 'generation': i.u32(),
            'flags0': i.words(4), 'vars0': i.words(128, True),
            'appearance_observers': i.u32(), 'battle_result_flags': i.u32(),
            'music_bank': i.i32(), 'music_id': i.i32(), 'music_started': i.u32(),
            'has_music_stop': i.u8(), 'music_stop_frame': i.u32(),
        }
    elif cid == 'ENTR':
        d['entry_members'] = i.u32()
        _req(0 < d['entry_members'] < 1 << 24, 'Save party entry list is invalid')
    elif cid == 'ACTR':
        look, member, count = struct.unpack('<iiI', i.take(12))
        _req(1 <= count <= 64 and -1 <= member < 24, 'Invalid field resume header')
        actors = [i.take(349) for _ in range(count)]
        slots = {struct.unpack_from('<i', actor, 80)[0] for actor in actors}
        _req(len(slots) == count and min(slots) == 0 and max(slots) < 64 and look in slots,
             'Invalid field resume actor slots')
        _req(all(actor[-1] in (0, 1) for actor in actors), 'Invalid field resume animation marker')
        d['field_resume'] = {'look_actor_slot': look, 'control_member': member,
                             'actors': [actor.hex() for actor in actors]}
    elif cid == 'BAG3':
        wallet = i.i32()
        _req(0 <= wallet <= 99999999, 'Save third wallet is impossible')
        d['third_bag'] = {'wallet': wallet, 'abilities': i.take(16).hex(), 'magic': i.take(32).hex()}
    elif cid == 'SUSP':
        d['session'] = decode_session(i.take(len(i.d)).decode('latin-1'))
    elif cid == 'PROF':
        a, b, c, z = i.u8(), i.u8(), i.u8(), i.u8()
        _req(max(a, b, c) <= 1, 'Save profile is invalid')
        d['profiles'] = {'legacy_frequency_waits': a, 'legacy_relative_waits': b, 'legacy_teleport': c, '_reserved': z}
    i.end()


def _enc_chunk(cid, d):
    o = _Out()
    if cid == 'META':
        m = d['meta']
        reserved8, reserved16 = m.get('_reserved', (0, 0))
        o.u8(('normal', 'quick').index(m['kind'])); o.u8(reserved8); o.u16(reserved16)
        o.text(m['engine'], 0xffff); o.u64(m['game_data']); o.u64(m['artwork']); o.u64(m['saved_at']); o.u32(m['frames'])
        for k in POSITION_FIELDS:
            o.i32(m[k])
        o.u32(m['debug_profile']); o.text(m['leader'], NAME_MAX)
    elif cid == 'BANK':
        b = d['bank']
        for k in ('base_page', 'page', 'story', 'language', 'message_bank'):
            o.i32(b[k])
        for p in b['flags1']: o.words(p)
        o.words(b['flags2'])
        for p in b['flags3']: o.words(p)
        o.words(b['flags4']); o.u32(b['flags5'])
        for p in b['vars1']: o.words(p, True)
        o.words(b['vars3'], True)
        for p in b['vars4']: o.words(p, True)
    elif cid == 'BAGS':
        o.u32(d['bags']['active'])
        for p in d['bags']['counts']: o.words(p, True)
        for p in d['bags']['slots']: o.words(p, True)
    elif cid == 'GILS':
        o.u32(d['gil']['side']); o.words(d['gil']['wallets'], True)
    elif cid == 'PRTY':
        o.u32(d['party']['active'])
        for g in d['party']['groups']: o.words(g, True)
    elif cid == 'MEMB':
        o.u32(len(d['members']))
        for m in d['members']:
            img = bytes.fromhex(m['image'])
            _req(len(img) == MEMBER_SIZE, 'Member image must be 0x4c4 bytes')
            o.i32(m['id']); o.u32(MEMBER_SIZE); o.b += img
    elif cid == 'NAME':
        o.u32(len(d['names']))
        for n in d['names']: o.text(n, NAME_MAX)
    elif cid == 'PERS':
        p = d['pers']
        o.u32(p['learned_jobs']); o.words([p['config'][k] for k in CONFIG_NAMES], True)
        for h in p['shared_abilities']: o.b += _fixed_hex(h, 16)
        for h in p['shared_magic']: o.b += _fixed_hex(h, 32)
        o.u32(p['bag_side']); o.words(p['recollect'], True)
        o.words([p['rates'][k] for k in ('experience', 'gil', 'ap')], True)
    elif cid == 'WRLD':
        w = d['world']
        o.u8(0 if w['dungeon'] is None else 1)
        o.words(w['dungeon'] if w['dungeon'] is not None else w.get('dungeon_raw', [0, 0, 0, 0]), True)
        o.words(w['mini_map'], True)
    elif cid == 'RAND':
        r = d['random']
        o.u32(r['index']); o.b += _fixed_hex(r['state'], 624 * 4); o.u32(r['draws']); o.u64(r['battle_draws'])
    elif cid == 'MPNM':
        o.i32(d['meta']['map_name_id'])
    elif cid == 'MOVE':
        e = d['map_entry']
        o.words(e['request'], True); o.u32(e['generation'])
        o.words(e['flags0']); o.words(e['vars0'], True)
        o.u32(e['appearance_observers']); o.u32(e['battle_result_flags'])
        o.i32(e['music_bank']); o.i32(e['music_id']); o.u32(e['music_started'])
        o.u8(e['has_music_stop']); o.u32(e['music_stop_frame'])
    elif cid == 'ENTR':
        o.u32(d['entry_members'])
    elif cid == 'ACTR':
        resume = d['field_resume']
        o.i32(resume['look_actor_slot']); o.i32(resume['control_member'])
        o.u32(len(resume['actors']))
        for actor in resume['actors']:
            o.b += _fixed_hex(actor, 349)
    elif cid == 'BAG3':
        b = d['third_bag']
        o.i32(b['wallet']); o.b += _fixed_hex(b['abilities'], 16) + _fixed_hex(b['magic'], 32)
    elif cid == 'SUSP':
        o.b += d['session']['payload'].encode('ascii')
    elif cid == 'PROF':
        p = d['profiles']
        o.u8(p['legacy_frequency_waits']); o.u8(p['legacy_relative_waits']); o.u8(p['legacy_teleport'])
        o.u8(p.get('_reserved', 0))
    return bytes(o.b)


# --------------------------------------------------------------- semantics
def _validate(d):
    if 'session' in d:
        _req(decode_session(d['session']['payload']) == d['session'], 'Session inspection fields are read-only')
    _req(not ('field_resume' in d and 'map_entry' in d), 'Field resume cannot also request a map entry')
    m = d['meta']
    _req(m['kind'] in ('normal', 'quick'), 'Save type is unknown')
    _req(0 <= m['map'] <= 9999, 'Save map id is invalid')
    _req(0 <= m['layer'] < 16 and 0 <= m['x'] < 1024 and 0 <= m['y'] < 1024 and 0 <= m['direction'] < 8
         and 0 <= m['facing'] < 8, 'Save position is invalid')
    _req(m['debug_profile'] <= 16, 'Save debug profile is invalid')
    _req(-32768 <= m.get('map_name_id', 0) <= 32767, 'Save map name id is invalid')
    if 'map_entry' in d:
        e = d['map_entry']
        _req(len(e['request']) == 6 and len(e['flags0']) == 4 and len(e['vars0']) == 128,
             'Recovery map entry has the wrong shape')
        mid, layer, x, y, direction, mode = e['request']
        _req(0 <= mid <= 9999 and -1 <= layer < 16 and 0 <= x < 1024 and 0 <= y < 1024
             and 0 <= direction < 8 and mode == 0 and 0 < e['generation'] <= m['frames'] + 1,
             'Recovery map entry is invalid')
        _req(not e['battle_result_flags'] & ~0x600 and e['has_music_stop'] in (0, 1)
             and 0 <= e['music_bank'] <= 1 and 0 <= e['music_id'] <= 32767
             and 0 <= e['music_started'] <= m['frames'], 'Recovery music clock is invalid')
    b = d['bank']
    _req(0 <= b['base_page'] < 6 and 0 <= b['page'] < 6, 'Save event page is invalid')
    _req(0 <= b['story'] < 64 and 0 <= b['language'] < 16 and 0 <= b['message_bank'] < 64,
         'Save story registers are invalid')
    for k, pages, per in (('flags1', 6, 16), ('flags3', 6, 16), ('vars1', 6, 80), ('vars4', 6, 8)):
        _req(len(b[k]) == pages and all(len(p) == per for p in b[k]), f'{k} has the wrong shape')
    _req(len(b['flags2']) == 3 and len(b['flags4']) == 6 and len(b['vars3']) == 24, 'Bank arrays have the wrong shape')
    flags = [w for k in ('flags1', 'flags3') for p in b[k] for w in p] + b['flags2'] + b['flags4'] + [b['flags5']]
    _req(all(isinstance(w, int) and 0 <= w <= 0xffffffff for w in flags), 'Flag words are 32-bit')
    vs = [v for k in ('vars1', 'vars4') for p in b[k] for v in p] + b['vars3']
    _req(all(isinstance(v, int) and -2 ** 31 <= v < 2 ** 31 for v in vs), 'Variables are 32-bit')
    g = d['bags']
    _req(g['active'] < 3, 'Save item bag is invalid')
    _req(all(0 <= n <= 99 for p in g['counts'] for n in p), 'Save item quantity is impossible')
    _req(all(-1 <= n < 640 for p in g['slots'] for n in p), 'Save bag slot is invalid')
    _req(d['gil']['side'] < (3 if 'third_bag' in d else 2) and all(0 <= w <= 99999999 for w in d['gil']['wallets']), 'Save gil is impossible')
    p = d['party']
    _req(p['active'] < 3, 'Save party side is invalid')
    for grp in p['groups']:
        ids = [x for x in grp if x != -1]
        _req(len(grp) == 8 and all(-1 <= x < 24 for x in grp) and len(set(ids)) == len(ids),
             'Save party member is invalid')
    seen = set()
    for mm in d['members']:
        _req(0 <= mm['id'] < 24 and mm['id'] not in seen, 'Save member id is invalid')
        seen.add(mm['id'])
    _req(len(d['names']) >= len(d['members']), 'Save names do not cover its members')
    _req(all('\0' not in n for n in d['names']), 'Save name is invalid')
    _req(d['pers']['bag_side'] < (3 if 'third_bag' in d else 2) and all(0 <= v <= 100000 for v in d['pers']['rates'].values()),
         'Save rates are invalid')
    _req(d['random']['index'] <= 624, 'Save random state is invalid')


def member_fields(m) -> dict:
    """Named view of a member image. The raw editor allows HP, MP and name."""
    img = bytes.fromhex(m['image'])
    f = {k: struct.unpack_from(fmt, img, off)[0] for k, (off, fmt) in MEMBER_FIELDS.items()}
    f['name'] = img[:0x30].split(b'\0', 1)[0].decode('utf-8', 'replace')
    f['equipment'] = list(struct.unpack_from('<5H', img, 0x4e))
    f['job_levels'] = list(struct.unpack_from('<20b', img, 0xc4))
    f['job_caps'] = list(struct.unpack_from('<20b', img, 0xd8))
    f['ap'] = list(struct.unpack_from('<20H', img, 0xec))
    f['magic_learned'] = img[0x5c:0x7c].hex()
    f['ability_learned'] = img[0x9c:0xac].hex()
    f['ability_slots'] = list(struct.unpack_from('<6h', img, 0x304))
    f['job_system'] = bool(img[0xbc] & 1)
    f['level'] = struct.unpack_from('<b', img, 0x114)[0] + 1
    f['row'] = img[0x134] & 1
    f['innate_abilities'] = list(struct.unpack_from('<6h', img, 0x2f6))[:max(0, struct.unpack_from('<h', img, 0x2f4)[0])]
    f['castable_magic'] = img[0x2b4:0x2f4].hex()
    f['stats'] = list(struct.unpack_from('<5i', img, 0x1f8))
    return f


def set_member_points(image, field, points):
    offset, fmt = MEMBER_FIELDS[field]
    struct.pack_into(fmt, image, offset, points)
    if field == 'hp':
        status, _ = MEMBER_FIELDS['status']
        image[status] = (image[status] & ~0x80) | (0 if points else 0x80)


# ------------------------------------------------------------------ file
def decode(raw: bytes) -> dict:
    raw = bytes(raw)
    _req(HEADER <= len(raw) <= MAX_FILE, 'Save file has an invalid size')
    _req(raw[:4] == MAGIC, 'This is not an FFSeraph save')
    version, size, reserved, count, length, checksum = struct.unpack_from('<HHIIQQ', raw, 4)
    _req(size == HEADER, 'Save header is unsupported')
    _req(version >= 1, 'Save format is invalid')
    _req(version <= FORMAT, 'This save needs a newer reader')
    _req(length == len(raw) - HEADER, 'Save file is truncated or has trailing data')
    _req(fnv64(raw[:24], raw[HEADER:]) == checksum, 'Save file is damaged (checksum)')
    _req(1 <= count <= 64, 'Save chunk count is invalid')
    d = {'format': version, 'extensions': [], '_order': []}
    if reserved:
        d['_reserved'] = reserved
    at, seen = HEADER, set()
    map_name = None
    for _ in range(count):
        _req(at + 12 <= len(raw), 'Save chunk is truncated')
        cid = raw[at:at + 4].decode('latin-1')
        flags, n = struct.unpack_from('<II', raw, at + 4)
        at += 12
        _req(n <= len(raw) - at, 'Save chunk is truncated')
        _req(cid not in seen, 'Save repeats a chunk')
        seen.add(cid)
        data = raw[at:at + n]
        at += n
        d['_order'].append(cid)
        if cid in CHUNKS or cid in ADDITIONAL_CHUNKS:
            if cid in ('SUSP', 'ENTR', 'ACTR', 'BAG3'):
                _req(flags == REQUIRED, f'{cid} must be required data')
            if flags != ADDITIONAL_CHUNKS.get(cid, REQUIRED):
                d.setdefault('_chunk_flags', {})[cid] = flags
            if cid == 'MPNM':
                map_name = data
            else:
                _dec_chunk(cid, data, d)
        else:
            _req(not flags & REQUIRED, 'This save needs a newer reader (unknown required data)')
            d['extensions'].append({'id': cid, 'flags': flags, 'hex': data.hex()})
    _req(at == len(raw), 'Save has unexpected data')
    _req(all(c in seen for c in CHUNKS), 'Save is missing required data')
    if map_name is not None:
        _dec_chunk('MPNM', map_name, d)
    _validate(d)
    return d


def _check_edits(d, base):
    """Refuse changes to values that are engine-owned or engine-derived."""
    old = decode(base)
    if 'field_resume' in old:
        for member in d['members']:
            fields = member.pop('fields', None)
            _req(fields is None or fields == member_fields(member), 'Field resume member fields are read-only')
        _req(d == old, 'Idle field resumes are read-only')
        return
    if 'session' in old:
        for member in d['members']:
            fields = member.pop('fields', None)
            _req(fields is None or fields == member_fields(member), 'Suspended session member fields are read-only')
        _req(d == old, 'Suspended sessions are read-only; changing the anchor invalidates their verified continuation')
        return
    for k in ('format', '_reserved', '_order', '_chunk_flags', 'extensions', 'map_entry', 'session', 'entry_members', 'field_resume', 'third_bag'):
        _req(d.get(k) == old.get(k), f'{k} is read-only')
    for k in ('kind', 'engine', 'game_data', 'artwork', 'frames', 'debug_profile', '_reserved', 'map_name_id'):
        _req(d['meta'].get(k) == old['meta'].get(k), f'meta.{k} is read-only')
    if 'map_entry' in old:
        _req(all(d['meta'][k] == old['meta'][k] for k in POSITION_FIELDS)
             and d['bank'] == old['bank'], 'Recovery saves preserve the pending transition and story state')
    for k in ('base_page', 'story', 'language', 'message_bank'):
        _req(d['bank'][k] == old['bank'][k], f'bank.{k} is read-only')
    for k, why in (('random', 'engine RNG state'), ('profiles', 'engine behaviour profiles'),
                   ('pers', 'needs engine validation'), ('world', 'needs engine validation')):
        _req(d[k] == old[k], f'{k} is read-only ({why})')
    _req(d['bags']['active'] == old['bags']['active'] and d['bags']['slots'] == old['bags']['slots'],
         'Bag order is read-only; edit quantities only')
    for b in range(3):
        for i in range(640):
            n, was = d['bags']['counts'][b][i], old['bags']['counts'][b][i]
            if n != was:
                _req(was > 0 and isinstance(n, int) and 1 <= n <= 99,
                     f'bags.counts[{b}][{i}]: only quantities of items already held can change (1..99)')
    _req([m['id'] for m in d['members']] == [m['id'] for m in old['members']], 'Member records cannot be added or removed')
    _req(len(d['names']) == len(old['names']), 'The name table size is fixed')
    for m, o in zip(d['members'], old['members']):
        img, old_img = bytearray.fromhex(m['image']), bytes.fromhex(o['image'])
        _req(len(img) == MEMBER_SIZE, 'Member image must be 0x4c4 bytes')
        f = m.pop('fields', None)
        if f is not None:
            ref = member_fields(o)
            for k, v in f.items():
                if k not in MEMBER_EDITABLE and k != 'name':
                    _req(v == ref.get(k), f'members[{m["id"]}].{k} is read-only (engine-derived)')
            for k in ('hp', 'mp'):
                if k in f:
                    top = struct.unpack_from('<i', img, MEMBER_FIELDS['max_' + k][0])[0]
                    _req(isinstance(f[k], int) and 0 <= f[k] <= top, f'members[{m["id"]}].{k} must be 0..{top}')
                    struct.pack_into('<i', img, MEMBER_FIELDS[k][0], f[k])
            if 'name' in f and f['name'] != ref['name']:
                raw = str(f['name']).encode('utf-8')
                _req(0 < len(raw) <= NAME_MAX and b'\0' not in raw, 'Member name must be 1..47 bytes')
                img[:0x30] = raw + b'\0' * (0x30 - len(raw))
                d['names'][m['id']] = f['name']
        changed = [i for i in range(MEMBER_SIZE) if img[i] != old_img[i]]
        _req(all(i < 0x30 or 0x118 <= i < 0x120 for i in changed), f'members[{m["id"]}]: only HP, MP and the name can change')
        for field in ('hp', 'mp'):
            offset, fmt = MEMBER_FIELDS[field]
            points = struct.unpack_from(fmt, img, offset)[0]
            if points != struct.unpack_from(fmt, old_img, offset)[0]:
                maximum = struct.unpack_from(fmt, old_img, MEMBER_FIELDS['max_' + field][0])[0]
                _req(0 <= points <= maximum, f'members[{m["id"]}].{field} must be 0..{maximum}')
                set_member_points(img, field, points)
        if any(i < 0x30 for i in changed):
            nm = bytes(img[:0x30]).split(b'\0', 1)[0].decode('utf-8', 'replace')
            _req(d['names'][m['id']] == nm, f'members[{m["id"]}]: name table and image disagree')
        m['image'] = img.hex()
    for idx, (n, was) in enumerate(zip(d['names'], old['names'])):
        if n != was:
            _req(any(m['id'] == idx for m in d['members']), f'names[{idx}] has no member record')
            img = bytes.fromhex(next(m['image'] for m in d['members'] if m['id'] == idx))
            _req(img[:0x30].split(b'\0', 1)[0].decode('utf-8', 'replace') == n, f'names[{idx}]: edit the member name instead')


def encode(d: dict, base: bytes | None = None) -> bytes:
    """Rebuild a file. With ``base`` (the bytes ``d`` was decoded from) every edit
    is checked against it; without it ``d`` must already be engine-made."""
    d = copy.deepcopy(d)
    if base is not None:
        _check_edits(d, base)
    for m in d['members']:
        m.pop('fields', None)
    _validate(d)
    additions = []
    if 'map_name_id' in d['meta']:
        additions.append('MPNM')
    if 'map_entry' in d:
        additions.append('MOVE')
    if 'session' in d:
        additions.append('SUSP')
    for cid, key in (('BAG3', 'third_bag'), ('ENTR', 'entry_members'), ('ACTR', 'field_resume')):
        if key in d:
            additions.append(cid)
    ext = {e['id']: e for e in d['extensions']}
    _req(not (ext.keys() & (set(CHUNKS) | ADDITIONAL_CHUNKS.keys())), 'Extensions cannot replace known chunks')
    order = list(d.get('_order') or (*CHUNKS, *additions, *ext))
    order.extend(cid for cid in additions if cid not in order)
    body = bytearray()
    for cid in order:
        if cid in CHUNKS or cid in ADDITIONAL_CHUNKS:
            data = _enc_chunk(cid, d)
            flags = d.get('_chunk_flags', {}).get(cid, ADDITIONAL_CHUNKS.get(cid, REQUIRED))
        else:
            e = ext[cid]
            _req(not e['flags'] & REQUIRED, 'Unknown required chunks cannot be written')
            data, flags = bytes.fromhex(e['hex']), e['flags']
        body += cid.encode('latin-1') + struct.pack('<II', flags, len(data)) + data
    head = MAGIC + struct.pack('<HHIIQ', FORMAT, HEADER, d.get('_reserved', 0), len(order), len(body))
    out = head + struct.pack('<Q', fnv64(head, body)) + bytes(body)
    decode(out)
    return out


def persistent_fingerprint(d: dict) -> int:
    """FFSeraph nativePersistentFingerprint (no timestamp, engine or artwork)."""
    m = d['meta']
    parts = [struct.pack('<6iII', m['map'], m['layer'], m['x'], m['y'], m['direction'], m['facing'],
                         m['frames'], m['debug_profile'])]
    for cid in CHUNKS[1:]:
        parts += [cid.encode('latin-1'), _enc_chunk(cid, d)]
    for cid, key in (('BAG3', 'third_bag'), ('ENTR', 'entry_members')):
        if key in d:
            parts += [cid.encode('ascii'), _enc_chunk(cid, d)]
    return fnv64(*parts)


def summary(d: dict) -> str:
    m = d['meta']
    if 'session' in d:
        s = d['session']
        return (f"FFSeraph suspended session / Map {s['map']}, frame {s['frame']} / "
                f"anchor Map {m['map']} / {s['actions']}/12000 inputs / read-only")
    kind = 'recovery' if 'map_entry' in d else m['kind']
    return (f"FFSeraph {kind} save  /  {m['leader'] or 'Party'}  /  Map {m['map']} ({m['x']},{m['y']})  /  "
            f"{m['frames'] // 30 // 60} min  /  gil {(d['gil']['wallets'] + [d.get('third_bag', {}).get('wallet', 0)])[d['gil']['side']]}  /  engine {m['engine']}")


def dump_lines(d: dict) -> list:
    """Canonical lines, identical to FFSeraph tools/ffsave_dump.cpp."""
    m, b, g = d['meta'], d['bank'], d['gil']
    out = [f"meta kind={('normal', 'quick').index(m['kind'])} engine={m['engine']} gameData={m['game_data']} "
           f"artwork={m['artwork']} savedAt={m['saved_at']} frames={m['frames']} map={m['map']} layer={m['layer']} "
           f"x={m['x']} y={m['y']} direction={m['direction']} facing={m['facing']} debug={m['debug_profile']} "
           f"leader={m['leader']}",
           f"bank base={b['base_page']} page={b['page']} story={b['story']} language={b['language']} "
           f"message={b['message_bank']} flags5={b['flags5']}",
           f"gil side={g['side']} wallets={g['wallets'][0]},{g['wallets'][1]} bag={d['bags']['active']}"]
    for bag in range(3):
        for i in range(640):
            c, s = d['bags']['counts'][bag][i], d['bags']['slots'][bag][i]
            if c or s:
                out.append(f'item bag={bag} id={i} count={c} slot={s}')
    out.append(f"party active={d['party']['active']} " + ' '.join(str(x) for grp in d['party']['groups'] for x in grp))
    for mm in d['members']:
        f = member_fields(mm)
        out.append(f"member id={mm['id']} name={d['names'][mm['id']]} job={f['job']} exp={f['exp']} "
                   f"hp={f['hp']}/{f['max_hp']} mp={f['mp']}/{f['max_mp']} status={f['status']}")
    p = d['pers']
    out.append(f"pers jobs={p['learned_jobs']} config=" + ''.join(f"{p['config'][k]}," for k in CONFIG_NAMES)
               + f" bagSide={p['bag_side']} rates={p['rates']['experience']},{p['rates']['gil']},{p['rates']['ap']}")
    r = d['random']
    st = bytes.fromhex(r['state'])
    out.append(f"rand index={r['index']} draws={r['draws']} battle={r['battle_draws']} "
               f"first={struct.unpack_from('<I', st, 0)[0]} last={struct.unpack_from('<I', st, 623 * 4)[0]}")
    w, pr = d['world'], d['profiles']
    out.append(f"world dungeon={'none' if w['dungeon'] is None else w['dungeon'][0]} profiles="
               f"{pr['legacy_frequency_waits']}{pr['legacy_relative_waits']}{pr['legacy_teleport']} "
               f"extensions={len(d['extensions'])}")
    if 'session' in d:
        s = d['session']
        out.append(f"session runtime={s['runtime']} frame={s['frame']} map={s['map']} inputs={s['inputs']} "
                   f"ticks={s['ticks']} endpoint={s['state']} layout={s['layout']}")
    out.append(f'persistent={persistent_fingerprint(d)}')
    return out


class NativeSaveFile:
    """Save Editor adapter with ``save_edit.SaveFile``'s interface (one slot)."""
    SLOTS = 1

    def __init__(self, data: bytes):
        self.data = bytes(data)
        decode(self.data)

    @classmethod
    def load(cls, path):
        with open(path, 'rb') as fh:
            return cls(fh.read())

    def save(self, path):
        write_edited_file(path, self.data)

    def header(self) -> dict:
        return {'magic': 'FFSV', 'last_slot': 0, 'engine': decode(self.data)['meta']['engine']}

    def state(self, slot) -> str:
        return 'ok' if slot == 0 else 'empty'

    def restore_active_party(self):
        """Refill the active party's HP and MP, clearing KO for revived members."""
        d = decode(self.data)
        _req('session' not in d and 'field_resume' not in d, 'Suspended sessions and idle field resumes are read-only')
        group = d['party']['groups'][d['party']['active']]
        roster = {member['id']: member for member in d['members']}
        active = {member_id for member_id in group if member_id >= 0}
        _req(active and active <= roster.keys(), 'The active party is empty or has missing character records')
        for member_id in active:
            member = roster[member_id]
            fields = member_fields(member)
            image = bytearray.fromhex(member['image'])
            for field in ('hp', 'mp'):
                set_member_points(image, field, fields['max_' + field])
            member['image'] = image.hex()
        self.data = encode(d)

    def decode(self, slot) -> dict:
        _req(slot == 0, 'FFSeraph saves have one slot')
        d = decode(self.data)
        d.pop('_order', None)
        for m in d['members']:
            m['fields'] = member_fields(m)
        return d

    def encode(self, slot, d: dict) -> None:
        _req(slot == 0, 'FFSeraph saves have one slot')
        try:
            d = copy.deepcopy(d)
            old = decode(self.data)
            d['_order'] = old['_order']
            # Map names were exported as opaque chunks by older FFOracle builds.
            if 'map_name_id' in old['meta'] and 'map_name_id' not in d['meta']:
                for extension in d['extensions'][:]:
                    if extension['id'] == 'MPNM' and bytes.fromhex(extension['hex']) == _enc_chunk('MPNM', old):
                        d['meta']['map_name_id'] = old['meta']['map_name_id']
                        d['extensions'].remove(extension)
            self.data = encode(d, self.data)
        except FFSeraphSaveError:
            raise
        except (KeyError, TypeError, ValueError, struct.error, IndexError, OverflowError) as exc:
            raise FFSeraphSaveError(f'Invalid save fields ({exc})') from exc

    def summary(self, slot) -> str:
        _req(slot == 0, 'FFSeraph saves have one slot')
        return summary(decode(self.data))
