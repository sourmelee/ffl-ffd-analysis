"""Compound save edits backed by the game data and checked on a working copy."""
from dataclasses import dataclass
import struct

from ..formats import ffseraph_save as FS
from ..formats.save_edit import SaveEditError

DIRECTIONS = ('North', 'South', 'West', 'East', 'Northwest', 'Southwest', 'Northeast', 'Southeast')
EQUIPMENT = ('Right hand', 'Left hand', 'Head', 'Body', 'Accessory')
FACING = (0, 1, 2, 3, 0, 1, 0, 1)
STORY_BANKS = {
    'flags': ((1, 6, 512), (2, 0, 96), (3, 6, 512), (4, 6, 32), (5, 0, 32)),
    'vars': ((1, 6, 80), (3, 0, 24), (4, 6, 8)),
}
CONFIG_BOUNDS = {
    'active': (0, 1), 'battle_speed': (0, 5), 'message_speed': (0, 5), 'command_memory': (0, 1),
    'bgm_volume': (0, 100), 'se_volume': (0, 100), 'movement': (0, 2),
    'cursor': (0, 1), 'fixed_screen': (0, 1), 'soundtrack': (-1, 1),
}


def bits(value):
    if isinstance(value, dict):
        value = value['hex']
    if isinstance(value, str):
        value = int.from_bytes(bytes.fromhex(value), 'little')
    return {i for i in range(value.bit_length()) if value & (1 << i)}


def member_name(member_id, members):
    if member_id == -1:
        return 'Empty'
    name = members.get(member_id, {}).get('name')
    return f'{name}  [#{member_id}]' if isinstance(name, str) and name else f'Character #{member_id}'


def integer(value, low, high):
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise SaveEditError('Enter a whole number') from exc
    if not low <= result <= high:
        raise SaveEditError(f'Enter a number from {low:,} to {high:,}')
    return result


def members(data, native):
    if native:
        return {m['id']: m['fields'] for m in data['members']}
    return dict(enumerate(data['members']))


def get_value(data, path):
    for part in path:
        data = data[part]
    return data


def put_value(data, path, value):
    get_value(data, path[:-1])[path[-1]] = value


@dataclass(frozen=True)
class Control:
    label: str
    value: object
    choices: tuple = ()  # (value, display label)
    bounds: tuple | None = None

    def read(self, text):
        if self.choices:
            for value, label in self.choices:
                if label == text:
                    return value
            raise SaveEditError(f'Select {self.label.lower()} from the list')
        return integer(text, *self.bounds) if self.bounds is not None else text


def update_leader(data):
    party = data['party']
    idx = next((i for i in party['groups'][party['active']] if i >= 0), -1)
    data['meta']['leader'] = data['names'][idx] if 0 <= idx < len(data['names']) else ''


def assign_member(group, index, member_id):
    if member_id >= 0 and member_id in group:
        other = group.index(member_id)
        group[other] = group[index]
    group[index] = member_id


def set_inventory(data, bag, item_id, count, catalog):
    count = integer(count, 0, 99)
    counts = data['bags']['counts'][bag]
    slots = data['bags']['slots'][bag]
    if count and not counts[item_id]:
        record = catalog.records('items').get(item_id)
        if not record or not record.name or record.get('item_type') in (None, 25) or item_id == 0:
            raise SaveEditError('Select an item that can be carried in the bag')
        if item_id not in slots:
            if 0 not in slots:
                raise SaveEditError('This bag has no free item slot')
            slots[slots.index(0)] = item_id
    elif not count and item_id != 0:
        slots[:] = [0 if item == item_id else item for item in slots]
    counts[item_id] = count


def relocate(data, values, catalog):
    if 'map_entry' in data:
        raise SaveEditError('A recovery save needs its original map transition')
    map_id, layer, x, y, direction = values
    record = catalog.map_record(map_id)
    if not record or not record.retail_range:
        raise SaveEditError('Select a map in the game data')
    integer(layer, 0, min(record.layers, 16) - 1)
    integer(x, 0, min(record.width, 1024) - 1)
    integer(y, 0, min(record.height, 1024) - 1)
    integer(direction, 0, len(FACING) - 1)
    meta = data['meta']
    if map_id != meta['map']:
        meta['map_name_id'] = record.name_id
    meta.update(zip(FS.POSITION_FIELDS, (*values, FACING[direction])))


def story_path(kind, bank, page):
    key = f'{kind}{bank}'
    return (key, page) if any(number == bank and pages for number, pages, _ in STORY_BANKS[kind]) else (key,)


def story_entries(book, kind, bank, page):
    values = get_value(book, story_path(kind, bank, page))
    if kind == 'vars':
        return values
    words = values if isinstance(values, list) else (values,)
    return [int(bool(word & (1 << i))) for word in words for i in range(32)]


def story_edit(data, kind, bank, page, index, value):
    if 'map_entry' in data:
        raise SaveEditError('A recovery save needs its original story state')
    book = data['bank']
    path = story_path(kind, bank, page)
    if kind == 'flags':
        if isinstance(get_value(book, path), list):
            path += (index // 32,)
        bit = 1 << (index % 32)
        word = get_value(book, path)
        put_value(book, path, (word | bit) if value else (word & ~bit))
    else:
        put_value(book, (*path, index), value)


def edit_native(file, action, *args):
    """Apply one named command and publish only after format validation."""
    data = FS.decode(file.data)
    if 'session' in data:
        raise SaveEditError('Suspended sessions are read-only; changing the anchor invalidates their verified continuation')
    if action == 'party':
        group, index, selected = args
        if selected >= 0 and not any(m['id'] == selected for m in data['members']):
            raise SaveEditError('The character is missing from this save')
        assign_member(data['party']['groups'][group], index, selected)
        if group == data['party']['active'] and all(m < 0 for m in data['party']['groups'][group]):
            raise SaveEditError('Keep at least one character in the active party')
        update_leader(data)
    elif action == 'active_party':
        selected, = args
        if all(m < 0 for m in data['party']['groups'][selected]):
            raise SaveEditError('Select a party with at least one character')
        data['party']['active'] = selected
        update_leader(data)
    elif action == 'character':
        member_id, field, value = args
        record = next(m for m in data['members'] if m['id'] == member_id)
        fields = FS.member_fields(record)
        image = bytearray.fromhex(record['image'])
        if field == 'name':
            raw = value.encode('utf-8')
            if not 0 < len(raw) <= FS.NAME_MAX or b'\0' in raw:
                raise SaveEditError('Names must use 1 to 47 UTF-8 bytes')
            image[:0x30] = raw.ljust(0x30, b'\0')
            data['names'][member_id] = value
            update_leader(data)
        elif field == 'row':
            image[0x134] = (image[0x134] & ~1) | integer(value, 0, 1)
        elif field in ('hp', 'mp'):
            at, fmt = FS.MEMBER_FIELDS[field]
            points = integer(value, 0, fields['max_' + field])
            struct.pack_into(fmt, image, at, points)
            if field == 'hp':
                image[0x120] = (image[0x120] & ~0x80) | (0 if points else 0x80)
        elif field == 'jp' and fields['job_system']:
            image[0xc0] = integer(value, 0, 255)
        else:
            raise SaveEditError('That character field is read-only')
        record['image'] = image.hex()
    elif action == 'learn_job':
        job_id, = args
        data['pers']['learned_jobs'] |= 1 << integer(job_id, 0, 19)
    elif action == 'item':
        set_inventory(data, *args)
    elif action == 'position':
        relocate(data, *args)
    elif action == 'story':
        story_edit(data, *args)
    elif action == 'config':
        key, value = args
        data['pers']['config'][key] = integer(value, *CONFIG_BOUNDS[key])
    elif action in ('gil', 'rate'):
        index, amount = args
        if action == 'gil':
            data['gil']['wallets'][index] = integer(amount, 0, 99999999)
        else:
            data['pers']['rates'][index] = integer(amount, 0, 100000)
    else:
        raise ValueError(f'Unknown save edit {action}')
    file.data = FS.encode(data)
