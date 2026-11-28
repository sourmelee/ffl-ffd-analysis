"""Structured view of the original game's ``save.bin`` — decode a slot record to plain data
(JSON-able), edit it, encode it back with valid checksums.

Built on the ARM-verified layout of :mod:`ffd.formats.android_save` (``docs/formats/saves.md``).
Encoding **starts from the original record** and writes only the fields the structured view
names, so bytes it does not describe survive untouched; both checksums are recomputed.

Round trips are exact: ``encode(decode(rec), rec) == rec`` for every record, and for writer
output ``encode(decode(rec), zeros) == rec`` (every byte the game writes is covered).
``tools/save_edit.py selftest [--arm]`` checks both and loads edited fields back through
``GetGameData`` (the model, or the original under emulation) to confirm each lands where the
game reads it.

Load-side quirks of the original that an editor should know (``saves.md``):

* members 1..23's permanent HP / MP bonus (``bonus_hp`` / ``bonus_mp``) are **ignored** on
  load — every member takes member 0's;
* ``map_name_id`` (0x2af9) only feeds the slot summary; ``GetGameData`` reads 0x2afb;
* a member's ``status`` bit 1 loads as status bit 13;
* ``play_ticks_k`` is play time in thousands of ticks (15 ticks per second).
"""

from __future__ import annotations

import os
import struct
import tempfile
from pathlib import Path

from . import android_save as AS

FILE_SLOTS = 16


class SaveEditError(ValueError):
    """A value outside its field's range, or a malformed structure (message names the path)."""


def same_file(first, second):
    first, second = Path(first), Path(second)
    if first.resolve() == second.resolve():
        return True
    try:
        return first.samefile(second)
    except FileNotFoundError:
        return False


def write_edited_file(path, data, *, original=None):
    """Write atomically. An in-place edit checks its source and keeps each backup."""
    path = Path(path).resolve()
    backup = None
    if original is not None:
        if path.read_bytes() != original:
            raise SaveEditError('The save changed on disk. Save your edits to a different file or reopen it.')
        if data == original:
            return None
        backup = path.with_name(path.name + '.bak')
        number = 2
        while True:
            try:
                with backup.open('xb') as out:
                    out.write(original)
                break
            except FileExistsError:
                backup = path.with_name(f'{path.name}.bak.{number}')
                number += 1
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(data)
        if original is not None and path.read_bytes() != original:
            raise SaveEditError('The save changed on disk. Save your edits to a different file or reopen it.')
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return backup


# ------------------------------------------------------------------ primitives ----
_KINDS = {'u8': ('>B', 0, 0xff), 's8': ('>b', -0x80, 0x7f), 'u16': ('>H', 0, 0xffff),
          's16': ('>h', -0x8000, 0x7fff), 'u32': ('>I', 0, 0xffffffff),
          's32': ('>i', -0x80000000, 0x7fffffff)}


def _get(buf, off, kind):
    return struct.unpack_from(_KINDS[kind][0], buf, off)[0]


def _put(buf, off, kind, v, path):
    fmt, lo, hi = _KINDS[kind]
    if isinstance(v, bool) or not isinstance(v, int):
        raise SaveEditError(f'{path}: expected an integer, got {v!r}')
    if not lo <= v <= hi:
        raise SaveEditError(f'{path}: {v} outside {kind} ({lo}..{hi})')
    struct.pack_into(fmt, buf, off, v)


def _hex(buf, off, n):
    return bytes(buf[off:off + n]).hex()


def _put_hex(buf, off, n, v, path):
    try:
        b = bytes.fromhex(v)
    except (TypeError, ValueError):
        raise SaveEditError(f'{path}: expected {n} bytes as hex, got {v!r}') from None
    if len(b) != n:
        raise SaveEditError(f'{path}: expected {n} bytes, got {len(b)}')
    buf[off:off + n] = b


def _list(v, n, path):
    if not isinstance(v, list) or len(v) != n:
        raise SaveEditError(f'{path}: expected a list of {n}')
    return v


#: flat header fields: name → (offset, kind)
HEADER = {
    'version': (0x00, 'u8'), 'state_1a170': (0x01, 'u16'), 'play_ticks_k': (0x03, 's32'),
    'story_bank': (0x13, 'u8'), 'story_bank_max': (0x14, 's8'), 'state_1a178': (0x15, 'u16'),
    'flag_bank5': (0x17, 'u16'), 'b_42d28': (0x1e, 's8'), 'b_35bb8': (0x1f, 's8'),
    'bag_in_use': (0x20, 's8'), 'party_side': (0x16a1, 's8'), 'map_name_id': (0x2af9, 's16'),
    'map_id': (0x2bfa, 's16'), 'b_35ba0': (0x3ad9, 'u8'),
}
LISTS = {  # name → [(offset, kind), ...]
    'gil': [(0x07, 'u32'), (0x0b, 'u32'), (0x0f, 'u32')],
    'options': [(0x19 + k, 's8') for k in range(5)],
    'memory': [(0x16c3 + k, 'u8') for k in range(5)],
    'field_bytes': [(0x2c0a, 'u8'), (0x2c12, 'u8'), (0x2c1a, 'u8'), (0x2c22, 'u8')],
    'dungeon_reset': [(0x3ad4, 's16'), (0x3ad7, 'u8'), (0x3ad8, 'u8'), (0x3ad6, 'u8')],
    'saved_at': [(0x3ae0 + k, 'u8') for k in range(6)],
}
HEXES = {'entry_bits': (0x16c0, 3), 'learned_jobs': (0x1758, 3)}
CONFIG = {'present': (0x3ada, 'u8'), 'bgm_volume': (0x3adb, 'u8'), 'se_volume': (0x3adc, 'u8'),
          'b_1a140': (0x3add, 'u8'), 'fix_screen': (0x3ade, 'u8'), 'b_1a144': (0x3adf, 'u8')}

MEMBER = {  # relative to 0x1761 + i·0xd1 … as offsets from the record base of member 0
    'job': (0x1791, 'u8'), 'party_value': (0x1792, 'u8'), 'exp': (0x1793, 'u32'),
    'hp': (0x1797, 's16'), 'mp': (0x1799, 's16'), 'bonus_hp': (0x179b, 'u16'),
    'bonus_mp': (0x179d, 'u16'), 'status': (0x179f, 'u8'), 'b_58': (0x17aa, 'u8'),
}
MEMBER_LISTS = {'equipment': [(0x17a0 + 2 * k, 'u16') for k in range(5)],
                'abilities': [(0x17ab + k, 'u8') for k in range(6)]}
MEMBER_HEX = {'magic_learned': (0x17b1, 32), 'ability_learned': (0x17d1, 16)}   # M+0x5c / +0x9c
NAME_MAX = 0x2f


# ------------------------------------------------------------------- the record ----
def _decode_name(raw: bytes):
    """UTF-8 text, or ``{"hex": ...}`` for bytes that are not clean UTF-8 (or hold a NUL)."""
    try:
        if b'\0' not in raw:
            return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    return {'hex': raw.hex()}


def _encode_name(v, path) -> bytes:
    if isinstance(v, dict) and 'hex' in v:
        try:
            b = bytes.fromhex(v['hex'])
        except ValueError:
            raise SaveEditError(f'{path}: bad hex') from None
    elif isinstance(v, str):
        b = v.encode('utf-8')
    else:
        raise SaveEditError(f'{path}: expected a string or {{"hex": ...}}')
    if len(b) > NAME_MAX:
        raise SaveEditError(f'{path}: {len(b)} bytes (max {NAME_MAX})')
    if isinstance(v, str) and b'\0' in b:
        raise SaveEditError(f'{path}: embedded NUL')
    return b


def _vm_layout():
    """[(section, bank, pages or None, words, kind)] in record order."""
    out = []
    for i, t in enumerate(AS.SAVE_FLAG_TYPES):
        out.append(('flags', t, None if i == 1 else AS.PAGES, AS.FLAG_SIZES[t], 'u32'))
    for i, t in enumerate(AS.SAVE_VAR_TYPES):
        out.append(('vars', t, None if i == 1 else AS.PAGES, AS.VAR_SIZES[t], 's32'))
    return out


def decode_record(rec) -> dict:
    """The structured view of one 0x3b5c-byte slot record."""
    if len(rec) < AS.SAVE_SIZE:
        raise SaveEditError(f'record: {len(rec)} bytes, expected {AS.SAVE_SIZE:#x}')
    d = {'checksum_ok': rec[AS.CHECKSUM] == AS.checksum(rec)}
    for k, (off, kind) in HEADER.items():
        d[k] = _get(rec, off, kind)
    for k, spec in LISTS.items():
        d[k] = [_get(rec, off, kind) for off, kind in spec]
    for k, (off, n) in HEXES.items():
        d[k] = _hex(rec, off, n)
    d['parties'] = [[_get(rec, 0x16a2 + 8 * s + j, 's8') for j in range(8)] for s in range(3)]
    bags = []
    for b in range(AS.BAGS):
        qty = {str(i): rec[0x21 + 0x780 * b + i] for i in range(AS.BAG_SLOTS) if rec[0x21 + 0x780 * b + i]}
        order = [_get(rec, 0x2a1 + 0x780 * b + 2 * i, 's16') for i in range(AS.BAG_SLOTS)]
        while order and order[-1] == 0:
            order.pop()
        bags.append({'quantities': qty, 'order': order,
                     'magic_learned': _hex(rec, 0x16c8 + 0x20 * b, 0x20),
                     'ability_learned': _hex(rec, 0x1728 + 0x10 * b, 0x10)})
    d['bags'] = bags
    members = []
    for i in range(AS.MEMBERS):
        o = i * AS.MEMBER_REC
        n = rec[o + 0x1761]
        m = {'name': _decode_name(bytes(rec[o + 0x1762:o + 0x1762 + min(n, NAME_MAX)]))}
        for k, (off, kind) in MEMBER.items():
            m[k] = _get(rec, o + off, kind)
        for k, spec in MEMBER_LISTS.items():
            m[k] = [_get(rec, o + off, kind) for off, kind in spec]
        for k, (off, ln) in MEMBER_HEX.items():
            m[k] = _hex(rec, o + off, ln)
        if i < 8 or any(rec[o + 0x17e1:o + 0x1832]):     # only members 0..7 normally have them
            m['jp'] = rec[o + 0x17e1]
            m['job_levels'] = list(rec[o + 0x17e2:o + 0x17f6])
            m['job_level_caps'] = list(rec[o + 0x17f6:o + 0x180a])
            m['job_ap'] = [_get(rec, o + 0x180a + 2 * k, 'u16') for k in range(20)]
        members.append(m)
    d['members'] = members
    vm, off = {'flags': {}, 'vars': {}}, AS.FIELD_BLOCK
    for sec, bank, pages, n, kind in _vm_layout():
        if pages is None:
            vals = [_get(rec, off + 4 * k, kind) for k in range(n)]
            off += 4 * n
        else:
            vals = [[_get(rec, off + 4 * (p * n + k), kind) for k in range(n)] for p in range(pages)]
            off += 4 * n * pages
        vm[sec][str(bank)] = vals
    vm['timer_flags'] = rec[off]                  # FieldClass byte 0 (the script timer's flags)
    vm['timer_ticks'] = _get(rec, off + 1, 'u32')  # FC+4, 15 ticks per second
    d['event_vm'] = vm
    d['config'] = {k: _get(rec, off_, kind) for k, (off_, kind) in CONFIG.items()}
    return d


def encode_record(d: dict, base) -> bytearray:
    """``base`` (the original record) with every field of ``d`` written back; the checksum is
    recomputed.  Keys missing from ``d`` leave their bytes alone; unknown keys are refused."""
    rec = bytearray(base[:AS.SAVE_SIZE])
    if len(rec) != AS.SAVE_SIZE:
        raise SaveEditError('base record too short')
    known = set(HEADER) | set(LISTS) | set(HEXES) | {'checksum_ok', 'parties', 'bags', 'members',
                                                      'event_vm', 'config'}
    extra = set(d) - known
    if extra:
        raise SaveEditError(f'unknown keys: {sorted(extra)}')
    for k, (off, kind) in HEADER.items():
        if k in d:
            _put(rec, off, kind, d[k], k)
    for k, spec in LISTS.items():
        if k in d:
            for j, ((off, kind), v) in enumerate(zip(spec, _list(d[k], len(spec), k))):
                _put(rec, off, kind, v, f'{k}[{j}]')
    for k, (off, n) in HEXES.items():
        if k in d:
            _put_hex(rec, off, n, d[k], k)
    if 'parties' in d:
        for s, row in enumerate(_list(d['parties'], 3, 'parties')):
            for j, v in enumerate(_list(row, 8, f'parties[{s}]')):
                _put(rec, 0x16a2 + 8 * s + j, 's8', v, f'parties[{s}][{j}]')
    if 'bags' in d:
        for b, bag in enumerate(_list(d['bags'], AS.BAGS, 'bags')):
            p = f'bags[{b}]'
            if 'quantities' in bag:
                q = bag['quantities']
                if not isinstance(q, dict):
                    raise SaveEditError(f'{p}.quantities: expected {{item id: count}}')
                arr = [0] * AS.BAG_SLOTS
                for key, v in q.items():
                    try:
                        i = int(key)
                    except (TypeError, ValueError):
                        raise SaveEditError(f'{p}.quantities: bad item id {key!r}') from None
                    if not 0 <= i < AS.BAG_SLOTS:
                        raise SaveEditError(f'{p}.quantities: item id {i} outside 0..639')
                    arr[i] = v
                for i, v in enumerate(arr):
                    _put(rec, 0x21 + 0x780 * b + i, 'u8', v, f'{p}.quantities[{i}]')
            if 'order' in bag:
                o = bag['order']
                if not isinstance(o, list) or len(o) > AS.BAG_SLOTS:
                    raise SaveEditError(f'{p}.order: expected a list of at most 640')
                for i in range(AS.BAG_SLOTS):
                    _put(rec, 0x2a1 + 0x780 * b + 2 * i, 's16', o[i] if i < len(o) else 0,
                         f'{p}.order[{i}]')
            if 'magic_learned' in bag:
                _put_hex(rec, 0x16c8 + 0x20 * b, 0x20, bag['magic_learned'], f'{p}.magic_learned')
            if 'ability_learned' in bag:
                _put_hex(rec, 0x1728 + 0x10 * b, 0x10, bag['ability_learned'], f'{p}.ability_learned')
    if 'members' in d:
        for i, m in enumerate(_list(d['members'], AS.MEMBERS, 'members')):
            o, p = i * AS.MEMBER_REC, f'members[{i}]'
            if 'name' in m:
                nb = _encode_name(m['name'], p + '.name')
                old = min(rec[o + 0x1761], NAME_MAX)
                if nb != bytes(rec[o + 0x1762:o + 0x1762 + old]):
                    rec[o + 0x1761] = len(nb)
                    rec[o + 0x1762:o + 0x1762 + NAME_MAX] = nb + bytes(NAME_MAX - len(nb))
            for k, (off, kind) in MEMBER.items():
                if k in m:
                    _put(rec, o + off, kind, m[k], f'{p}.{k}')
            for k, spec in MEMBER_LISTS.items():
                if k in m:
                    for j, ((off, kind), v) in enumerate(zip(spec, _list(m[k], len(spec), p + '.' + k))):
                        _put(rec, o + off, kind, v, f'{p}.{k}[{j}]')
            for k, (off, ln) in MEMBER_HEX.items():
                if k in m:
                    _put_hex(rec, o + off, ln, m[k], f'{p}.{k}')
            if 'jp' in m:
                _put(rec, o + 0x17e1, 'u8', m['jp'], p + '.jp')
            for k, base_off in (('job_levels', 0x17e2), ('job_level_caps', 0x17f6)):
                if k in m:
                    for j, v in enumerate(_list(m[k], 20, p + '.' + k)):
                        _put(rec, o + base_off + j, 'u8', v, f'{p}.{k}[{j}]')
            if 'job_ap' in m:
                for j, v in enumerate(_list(m['job_ap'], 20, p + '.job_ap')):
                    _put(rec, o + 0x180a + 2 * j, 'u16', v, f'{p}.job_ap[{j}]')
    if 'event_vm' in d:
        vm, off = d['event_vm'], AS.FIELD_BLOCK
        for sec, bank, pages, n, kind in _vm_layout():
            vals = vm.get(sec, {}).get(str(bank))
            size = 4 * n * (pages or 1)
            if vals is not None:
                p = f'event_vm.{sec}.{bank}'
                rows = [vals] if pages is None else _list(vals, pages, p)
                for r_, row in enumerate(rows):
                    for k, v in enumerate(_list(row, n, p if pages is None else f'{p}[{r_}]')):
                        _put(rec, off + 4 * (r_ * n + k), kind, v, f'{p}[{r_}][{k}]' if pages else f'{p}[{k}]')
            off += size
        if 'timer_flags' in vm:
            _put(rec, off, 'u8', vm['timer_flags'], 'event_vm.timer_flags')
        if 'timer_ticks' in vm:
            _put(rec, off + 1, 'u32', vm['timer_ticks'], 'event_vm.timer_ticks')
    if 'config' in d:
        for k, (off, kind) in CONFIG.items():
            if k in d['config']:
                _put(rec, off, kind, d['config'][k], f'config.{k}')
    rec[AS.CHECKSUM] = AS.checksum(rec)
    return rec


# ------------------------------------------------------------ the resume block ----
def decode_resume(sus) -> dict:
    """The suspend record's resume block (slot 15, after the game record)."""
    off, charas = AS.SAVE_SIZE, []
    for _ in range(AS.CHARAS):
        row = []
        for size, flag in AS.RESUME_INFOS:
            kind = {2: 's32', 1: 's16'}.get(size, 'u8' if flag else 's8')
            row.append(_get(sus, off, kind))
            off += {2: 4, 1: 2, 0: 1}[size]
        charas.append(row)
    cmds = [_hex(sus, off + AS.CMD_SAVED * c, AS.CMD_SAVED) for c in range(AS.CHARAS)]
    off += AS.CMD_SAVED * AS.CHARAS
    return {'suspend_checksum_ok': sus[AS.SUSPEND_CHECKSUM] == AS.suspend_checksum(sus),
            'charas': charas, 'commands': cmds, 'tail': sus[off]}


def encode_resume(d: dict, sus: bytearray) -> None:
    off = AS.SAVE_SIZE
    if 'charas' in d:
        for c, row in enumerate(_list(d['charas'], AS.CHARAS, 'resume.charas')):
            row = _list(row, len(AS.RESUME_INFOS), f'resume.charas[{c}]')
            for w, ((size, flag), v) in enumerate(zip(AS.RESUME_INFOS, row)):
                kind = {2: 's32', 1: 's16'}.get(size, 'u8' if flag else 's8')
                _put(sus, off, kind, v, f'resume.charas[{c}][{w}]')
                off += {2: 4, 1: 2, 0: 1}[size]
    off = AS.SAVE_SIZE + AS.CHARAS * AS.RESUME_CHARA_BYTES
    if 'commands' in d:
        for c, v in enumerate(_list(d['commands'], AS.CHARAS, 'resume.commands')):
            _put_hex(sus, off + AS.CMD_SAVED * c, AS.CMD_SAVED, v, f'resume.commands[{c}]')
    if 'tail' in d:
        _put(sus, off + AS.CMD_SAVED * AS.CHARAS, 'u8', d['tail'], 'resume.tail')


# ------------------------------------------------------------------------ file ----
class SaveFile:
    """A whole ``save.bin`` (260 000 bytes) in memory."""

    def __init__(self, data: bytes):
        if len(data) < AS.slot_offset(AS.SUSPEND_SLOT) + AS.SUSPEND_SIZE:
            raise SaveEditError(f'save.bin too short: {len(data)} bytes')
        self.data = bytearray(data)

    @classmethod
    def load(cls, path):
        with open(path, 'rb') as fh:
            return cls(fh.read())

    def save(self, path):
        write_edited_file(path, self.data)

    # header
    def header(self) -> dict:
        h = self.data[:0x40]
        return {'magic': bytes(h[:4]).decode('latin-1'), 'byte5': h[5], 'last_slot': h[0xd],
                'purchases': [k for k in range(0x40 - 0x19) if h[0x19 + k]],
                'raw': bytes(h).hex()}

    # slots
    def slot_size(self, slot):
        return AS.SUSPEND_SIZE if slot == AS.SUSPEND_SLOT else AS.SAVE_SIZE

    def raw_slot(self, slot) -> bytearray:
        if not 0 <= slot < FILE_SLOTS:
            raise SaveEditError(f'slot {slot} outside 0..15')
        o = AS.slot_offset(slot)
        return bytearray(self.data[o:o + self.slot_size(slot)])

    def state(self, slot) -> str:
        rec = self.raw_slot(slot)
        if rec[0] == 0:
            return 'empty'
        if rec[0] != AS.VERSION:
            return f'bad version {rec[0]}'
        return 'ok' if rec[AS.CHECKSUM] == AS.checksum(rec) else 'bad checksum'

    def decode(self, slot) -> dict:
        raw = self.raw_slot(slot)
        d = decode_record(raw)
        if slot == AS.SUSPEND_SLOT:
            d['resume'] = decode_resume(raw)
        return d

    def encode(self, slot, d: dict) -> None:
        """Write the structured view ``d`` into slot ``slot`` (checksums recomputed)."""
        raw = self.raw_slot(slot)
        d = dict(d)
        resume = d.pop('resume', None)
        d.pop('suspend_checksum_ok', None)
        raw[:AS.SAVE_SIZE] = encode_record(d, raw)
        if slot == AS.SUSPEND_SLOT:
            if resume is not None:
                resume = dict(resume)
                resume.pop('suspend_checksum_ok', None)
                encode_resume(resume, raw)
            raw[AS.SUSPEND_CHECKSUM] = AS.suspend_checksum(raw)
        elif resume is not None:
            raise SaveEditError('resume data exists only in slot 15')
        o = AS.slot_offset(slot)
        self.data[o:o + len(raw)] = raw

    def copy_slot(self, src, dst) -> None:
        """Copy a game record between slots (the resume block stays with slot 15)."""
        if dst == AS.SUSPEND_SLOT:
            raise SaveEditError('refusing to write slot 15 from a normal slot: it has no resume block')
        rec = self.raw_slot(src)[:AS.SAVE_SIZE]
        o = AS.slot_offset(dst)
        self.data[o:o + AS.SAVE_SIZE] = rec

    def clear_slot(self, slot) -> None:
        """Mark a slot empty the way the menu sees it (version byte 0; the rest kept)."""
        o = AS.slot_offset(slot)
        self.data[o] = 0

    def summary(self, slot) -> str:
        st = self.state(slot)
        if st != 'ok':
            return st
        d = decode_record(self.raw_slot(slot))
        bag = d['bag_in_use']
        gil = d['gil'][bag] if 0 <= bag < 3 else '?'
        party = d['parties'][d['party_side']] if 0 <= d['party_side'] < 3 else []
        names = [d['members'][i]['name'] if isinstance(d['members'][i]['name'], str) else f'#{i}'
                 for i in party if 0 <= i < AS.MEMBERS]
        t = d['play_ticks_k'] * 1000 // 15
        return (f"ok  {t // 3600}:{t // 60 % 60:02d}  gil {gil}  bank {d['story_bank']}  "
                f"map {d['map_id']}  party {', '.join(names)}")
