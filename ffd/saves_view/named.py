"""Named, searchable pages for the Save Editor."""
from __future__ import annotations

import copy
from datetime import datetime

from ..battle.actor import STATUS_BITS
from ..formats.save_edit import SaveEditError
from ..gui_stub import messagebox, tk, ttk
from ..jobs.progression import member_progress_from_bytes
from ..text.system_message import LANGUAGES
from .model import (CONFIG_BOUNDS, STORY_BANKS, Control, DIRECTIONS, EQUIPMENT, assign_member, bits, cap_raise_limit,
                    edit_native, get_value, member_name, members, put_value, story_entries)

SECTIONS = ('Party', 'Characters', 'Jobs', 'Abilities', 'Spells', 'Items',
            'Equipment', 'Map position', 'Story progression', 'Settings')
MEMBER_SECTIONS = {'Characters', 'Jobs', 'Abilities', 'Spells', 'Equipment'}
ROW_CHOICES = ((0, 'Front'), (1, 'Back'))
FLAG_CHOICES = ((0, 'Clear'), (1, 'Set'))
CONFIG_LABELS = {
    'active': 'Battle mode', 'battle_speed': 'Battle speed', 'message_speed': 'Message speed',
    'command_memory': 'Command memory', 'bgm_volume': 'Music volume', 'se_volume': 'Sound effects volume',
    'movement': 'Movement', 'cursor': 'Cursor position', 'fixed_screen': 'Fixed screen', 'soundtrack': 'Soundtrack',
}
CONFIG_OPTIONS = {
    'active': ((0, 'Wait'), (1, 'Active')),
    'command_memory': ((0, 'Off'), (1, 'On')),
    'battle_speed': tuple((v, str(v + 1)) for v in range(6)),
    'message_speed': tuple((v, str(v + 1)) for v in range(6)),
    'soundtrack': ((-1, 'Default'), (0, 'Original'), (1, 'Chiptune')),
}


def counted(label, value, low, high):
    return Control(label, value, bounds=(low, high))


def choose(label, value, pairs):
    return Control(label, value, tuple(pairs))


def display_time(value):
    if not value:
        return 'Unavailable'
    try:
        return datetime.fromtimestamp(value).strftime('%Y-%m-%d %H:%M')
    except (ValueError, OSError, OverflowError):
        return str(value)


class NamedSaveView(ttk.Frame):
    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.data = None
        self.native = False
        self.char_id = None
        self.party_side = None
        self.bag_id = None
        self.actions = {}
        self.section = tk.StringVar(value=SECTIONS[0])
        self.scope = tk.StringVar()
        self.search = tk.StringVar()
        self.description = tk.StringVar()
        self.row_detail = tk.StringVar()

        selectors = ttk.Frame(self)
        selectors.pack(fill='x', padx=6, pady=(6, 3))
        ttk.Label(selectors, text='Section').pack(side='left')
        ttk.Combobox(selectors, textvariable=self.section, values=SECTIONS, state='readonly',
                     width=20).pack(side='left', padx=(4, 10))
        self.scope_box = ttk.Combobox(selectors, textvariable=self.scope, state='readonly', width=25)
        self.scope_box.pack(side='left')
        ttk.Label(selectors, text='Filter').pack(side='left', padx=(10, 4))
        ttk.Entry(selectors, textvariable=self.search, width=16).pack(side='left', fill='x', expand=True)
        self.section.trace_add('write', self._change_section)
        self.search.trace_add('write', lambda *_: self.render())
        self.scope_box.bind('<<ComboboxSelected>>', self._change_scope)

        self.buttons = ttk.Frame(self)
        self.buttons.pack(fill='x', padx=6, pady=3)
        ttk.Label(self, textvariable=self.description, wraplength=630, justify='left').pack(
            fill='x', padx=6, pady=(0, 5))

        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        self.table = ttk.Treeview(body, columns=('value', 'detail'), selectmode='browse', show='tree headings')
        for col, label, width in (('#0', 'Name', 215), ('value', 'Value', 160), ('detail', 'Details', 240)):
            self.table.heading(col, text=label)
            self.table.column(col, width=width, minwidth=70)
        self.table.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(body, orient='vertical', command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.table.bind('<Double-1>', self._edit_row)
        self.table.bind('<Return>', self._edit_row)
        self.table.bind('<<TreeviewSelect>>', self._select_row)
        detail = ttk.Label(self, textvariable=self.row_detail, wraplength=630, justify='left')
        detail.pack(fill='x', padx=6, pady=(5, 6))
        detail.bind('<Configure>', lambda event: detail.configure(wraplength=max(100, event.width - 2)))

    @property
    def catalog(self):
        return self.editor.save_catalog

    def refresh(self, data, native, reset=False):
        self.data, self.native = data, native
        if reset:
            self.char_id = self.party_side = self.bag_id = None
        self.render()

    def _change_section(self, *_):
        if self.search.get():
            self.search.set('')
        else:
            self.render()

    def _change_scope(self, _event):
        index = self.scope_box.current()
        if index < 0:
            return
        section = self.section.get()
        if section in MEMBER_SECTIONS:
            self.char_id = list(members(self.data, self.native))[index]
        elif section == 'Party':
            self.party_side = index
        elif section == 'Items':
            self.bag_id = index
        self.render()

    def _scopes(self, labels, index):
        self.scope_box.configure(values=tuple(labels), state='readonly' if labels else 'disabled')
        self.scope.set(labels[index] if labels else '')

    def render(self):
        top = self.table.yview()[0]
        self.table.delete(*self.table.get_children())
        for button in self.buttons.winfo_children():
            button.destroy()
        self.actions.clear()
        self.row_detail.set('')
        if self.data is None:
            self._scopes([], 0)
            self.description.set('Open an FFSeraph or Android save to view its contents.')
            return
        section = self.section.get()
        self.description.set('')
        roster = members(self.data, self.native)
        if section in MEMBER_SECTIONS:
            if not roster:
                self.description.set('This save contains no character records.')
                self._scopes([], 0)
                return
            if self.char_id not in roster:
                active = self.data['party']['active'] if self.native else self.data['party_side']
                groups = self.data['party']['groups'] if self.native else self.data['parties']
                active_group = groups[active] if 0 <= active < len(groups) else ()
                self.char_id = next((i for i in active_group if i in roster), next(iter(roster)))
            self._scopes([member_name(i, roster) for i in roster], list(roster).index(self.char_id))
        elif section == 'Party':
            active = self.data['party']['active'] if self.native else self.data['party_side']
            if self.party_side is None:
                self.party_side = active if 0 <= active < 3 else 0
            self._scopes([f'Party {i + 1}' + (' (active)' if i == active else '') for i in range(3)],
                         self.party_side)
        elif section == 'Items':
            active = self.data['bags']['active'] if self.native else self.data['bag_in_use']
            if self.bag_id is None:
                self.bag_id = active if 0 <= active < 3 else 0
            self._scopes([f'Bag {i + 1}' + (' (active)' if i == active else '') for i in range(3)],
                         self.bag_id)
        else:
            self._scopes([], 0)
        {
            'Party': self._party, 'Characters': self._characters, 'Jobs': self._jobs,
            'Abilities': self._abilities, 'Spells': self._spells, 'Items': self._items,
            'Equipment': self._equipment, 'Map position': self._position,
            'Story progression': self._story, 'Settings': self._settings,
        }[section]()
        if 'field_resume' in self.data:
            self.description.set('Idle field resume (read-only).')
        elif 'session' in self.data:
            self.description.set('Suspended session (read-only). Showing the saved anchor before session inputs.')
        self.table.yview_moveto(top)

    def _row(self, label, value, detail='', edit=None):
        terms = self.search.get().casefold().split()
        if not all(term in f'{label} {value} {detail}'.casefold() for term in terms):
            return
        if 'session' in self.data or 'field_resume' in self.data:
            edit = None
        if edit:
            detail = f'{detail}  ·  Editable' if detail else 'Editable'
        iid = self.table.insert('', 'end', text=label, values=(value, detail))
        if edit:
            self.actions[iid] = edit

    def _edit_row(self, event):
        iid = self.table.identify_row(event.y) if event.type == tk.EventType.ButtonPress else self.table.focus()
        action = self.actions.get(iid)
        if action:
            action()

    def _select_row(self, _event):
        if selection := self.table.selection():
            iid = selection[0]
            label = self.table.item(iid, 'text')
            value, detail = self.table.item(iid, 'values')
            self.row_detail.set('  ·  '.join(part for part in (label, value, detail) if part))
        else:
            self.row_detail.set('')

    def _button(self, label, action):
        if 'session' not in self.data and 'field_resume' not in self.data:
            ttk.Button(self.buttons, text=label, command=action).pack(side='left', padx=(0, 6))

    def _value(self, control, action):
        self._dialog(control.label, (control,), action)

    def _path_row(self, label, path, bounds, detail=''):
        value = get_value(self.data, path)
        edit = lambda: self._value(counted(label, value, *bounds), lambda v: self._legacy(lambda d: put_value(d, path, v)))
        self._row(label, value, detail, edit)

    def _native_row(self, label, value, operation, args, control, detail=''):
        self._row(label, value, detail, lambda: self._value(control, lambda v: self._write(operation, *args, v)))

    def _write(self, operation, *args):
        edit_native(self.editor.file, operation, *args)
        self.editor._named_saved()

    def _legacy(self, edit):
        data = copy.deepcopy(self.data)
        edit(data)
        self.editor.file.encode(self.editor.slot, data)
        self.editor._named_saved()

    def _party(self):
        roster = members(self.data, self.native)
        path = ('party', 'groups') if self.native else ('parties',)
        group = get_value(self.data, path)[self.party_side]
        active = self.data['party']['active'] if self.native else self.data['party_side']
        self.description.set('Double-click a position to select a character. Choosing someone already in this party swaps their positions.')
        choices = [(-1, 'Empty')] + [(i, member_name(i, roster)) for i in roster]
        if self.native and active != self.party_side and any(i >= 0 for i in group):
            self._button('Make active party', lambda: self._run(lambda: self._write('active_party', self.party_side)))
        if self.native and active == self.party_side and any(i in roster for i in group):
            self._button('Restore party HP / MP', lambda: self._run(self._restore_party))
        if self.native and 'map_entry' not in self.data and any(i in roster for i in group):
            self._button('Move member…', self._transfer_member)
        for index, member in enumerate(group):
            label = f'Position {index + 1}'
            control = choose(label, member, choices)
            if self.native:
                self._native_row(label, member_name(member, roster), 'party', (self.party_side, index), control)
            else:
                def change(value, index=index):
                    self._legacy(lambda d: assign_member(get_value(d, path)[self.party_side], index, value))

                self._row(label, member_name(member, roster), edit=lambda c=control, f=change: self._value(c, f))

    def _restore_party(self):
        self.editor.file.restore_active_party()
        self.editor._named_saved()

    def _transfer_member(self):
        roster = members(self.data, True)
        source = self.party_side
        group = self.data['party']['groups'][source]
        choices = [(i, member_name(i, roster)) for i in group if i in roster]
        if not choices:
            return
        destinations = [(i, f'Party {i + 1}') for i in range(3) if i != source]
        self._dialog('Move party member',
                     (choose('Member to move', choices[0][0], choices),
                      choose('Destination party', destinations[0][0], destinations)),
                     lambda member, destination: self._write('transfer_party_member', source, destination, member))

    def _characters(self):
        member = members(self.data, self.native)[self.char_id]
        self.description.set('Double-click a name or current stat to edit it.')
        self._row('Current job', self.catalog.label('jobs', member['job']))
        if self.native:
            self._row('Level', member['level'])
            self._native_row('Name', member['name'], 'character', (self.char_id, 'name'), Control('Name', member['name']))
            for field in ('hp', 'mp'):
                label = field.upper()
                value, maximum = member[field], member['max_' + field]
                self._native_row(label, f'{value} / {maximum}', 'character', (self.char_id, field),
                                 counted(label, value, 0, maximum))
            row = member['row']
            self._native_row('Battle row', ROW_CHOICES[row][1], 'character', (self.char_id, 'row'),
                             choose('Battle row', row, ROW_CHOICES))
        else:
            name = member['name']
            if isinstance(name, str):
                self._row('Name', name, edit=lambda: self._value(Control('Name', name), lambda v:
                          self._legacy(lambda d: put_value(d, ('members', self.char_id, 'name'), v))))
            for field in ('hp', 'mp'):
                self._path_row(field.upper(), ('members', self.char_id, field), (0, 32767))
        self._row('Experience', f"{member['exp']:,}")
        self._row('Permanent HP bonus', member['bonus_hp'])
        self._row('Permanent MP bonus', member['bonus_mp'])
        for label, stat in zip(('Strength', 'Speed', 'Vitality', 'Intellect', 'Mind'), member.get('stats', ())):
            self._row(label, stat)
        status = ', '.join('KO' if i == 7 else STATUS_BITS.get(i, f'Bit {i}').title()
                           for i in sorted(bits(member['status'] & 0xffffffff)))
        self._row('Status effects', status or 'None')

    def _jobs(self):
        member = members(self.data, self.native)[self.char_id]
        learned = bits(self.data['pers']['learned_jobs'] if self.native else self.data['learned_jobs'])
        self.description.set('Double-click a job to unlock it or raise its level cap. Each cap increase costs 1 JP.'
                             if self.native else 'Job levels, AP and caps are stored with the character.')
        progress = None
        if self.native and 'map_entry' not in self.data and member['job_system']:
            image = next(row['image'] for row in self.data['members'] if row['id'] == self.char_id)
            progress = member_progress_from_bytes(bytes.fromhex(image))
        self._row('Current job', self.catalog.label('jobs', member['job']))
        if self.native and member['job_system']:
            self._native_row('Job points', member['jp'], 'character', (self.char_id, 'jp'),
                             counted('Job points', member['jp'], 0, 255))
        elif 'jp' in member and not self.native:
            self._path_row('Job points', ('members', self.char_id, 'jp'), (0, 255))
        for job in range(1, 20):
            levels = member.get('job_levels', []) if member.get('job_system', True) else []
            caps = member.get('job_caps', member.get('job_level_caps', []))
            ap = member.get('ap', member.get('job_ap', []))
            label = self.catalog.label('jobs', job)
            state = 'Unlocked' if job in learned else 'Locked'
            detail = f'Level {levels[job]} / {caps[job]}  ·  {ap[job]} AP' if levels else ''
            action = None
            record = self.catalog.records('jobs').get(job)
            if self.native and job not in learned and record and record.name:
                action = lambda j=job, label=label: self._run(lambda: self._write('learn_job', j)) if messagebox.askyesno(
                    'Unlock job', f'Unlock {label}?', parent=self) else None
            elif progress is not None:
                limit = cap_raise_limit(self.catalog.job_progression.get(job), progress, self.data['pers']['learned_jobs'])
                if limit:
                    control = counted(f'{label} cap levels to buy (1 JP each)', 1, 1, limit)
                    action = lambda j=job, c=control: self._value(c, lambda steps:
                        self._write('raise_job_cap', self.char_id, j, steps, self.catalog))
            self._row(label, state, detail, action)

    def _knowledge(self, member, stem):
        personal = bits(member[stem + '_learned'])
        if self.native:
            pers = self.data['pers']
            key = 'shared_abilities' if stem == 'ability' else 'shared_magic'
            if pers['bag_side'] == 2:
                return personal, bits(self.data['third_bag']['abilities' if stem == 'ability' else 'magic'])
            return personal, bits(pers[key][pers['bag_side']])
        bag = self.data['bag_in_use']
        shared = bits(self.data['bags'][bag][stem + '_learned']) if 0 <= bag < 3 else set()
        return personal, shared

    def _abilities(self):
        member = members(self.data, self.native)[self.char_id]
        personal, shared = self._knowledge(member, 'ability')
        equipped = member['ability_slots'][:max(0, member['ability_cells'])] if self.native else member['abilities']
        innate = member.get('innate_abilities', ())
        self.description.set('Equipped slots, innate abilities and learned abilities from the character and active shared table.')
        for index, ability in enumerate(equipped, 1):
            self._row(f'Ability slot {index}', self.catalog.label('abilities', ability) if ability > 0 else 'Empty')
        for ability in sorted(personal | shared | {i for i in innate if i > 0}):
            sources = ', '.join(label for values, label in ((personal, 'Personal'), (shared, 'Shared'),
                                (innate, 'Innate')) if ability in values)
            self._row(self.catalog.label('abilities', ability), sources, self._record_detail('abilities', ability))

    def _spells(self):
        member = members(self.data, self.native)[self.char_id]
        personal, shared = self._knowledge(member, 'magic')
        castable = bits(member.get('castable_magic', ''))
        self.description.set('Spell knowledge and current casting access. Access depends on job and equipped abilities.')
        for spell in sorted(personal | shared | castable):
            sources = ', '.join(label for values, label in ((personal, 'Personal'), (shared, 'Shared')) if spell in values)
            detail = self._record_detail('magic', spell)
            if spell in castable:
                detail = f'Castable  ·  {detail}' if detail else 'Castable'
            self._row(self.catalog.label('magic', spell), sources or 'Granted', detail)
        if not (personal or shared or castable):
            self._row('Spells', 'None')

    def _equipment(self):
        member = members(self.data, self.native)[self.char_id]
        self.description.set('The equipped items for this character. Change equipment in the game to refresh its stats and effects.')
        for label, item in zip(EQUIPMENT, member['equipment']):
            self._row(label, self.catalog.label('items', item) if item else 'Empty',
                      self._record_detail('items', item) if item else '')

    def _items(self):
        self.description.set('Double-click a quantity to edit it. Set the quantity to zero to remove the stack.')
        bag = self.bag_id
        wallets = self.data['gil']['wallets'] if self.native else self.data['gil']
        for i, amount in enumerate(wallets):
            label = f'Gil · Wallet {i + 1}'
            if self.native:
                detail = 'Active wallet' if i == self.data['gil']['side'] else ''
                self._native_row(label, f'{amount:,}', 'gil', (i,), counted(label, amount, 0, 99999999), detail)
            else:
                self._path_row(label, ('gil', i), (0, 99999999), 'Active wallet' if i == self.data['bag_in_use'] else '')
        if self.native:
            counts = {i: count for i, count in enumerate(self.data['bags']['counts'][bag]) if count}
            choices = [(i, self.catalog.label('items', i)) for i, r in self.catalog.records('items').items()
                       if 0 < i < 640 and i not in counts and r.name and r.get('item_type') not in (None, 25)]
            if choices:
                self._button('Add item…', lambda: self._dialog('Add item', (
                    choose('Item', choices[0][0], choices), counted('Quantity', 1, 1, 99)),
                    lambda item, count: self._write('item', bag, item, count, self.catalog)))
            for item, count in counts.items():
                label = self.catalog.label('items', item)
                self._row(label, count, self._record_detail('items', item), lambda i=item, c=count, label=label:
                          self._value(counted(label, c, 0, 99), lambda qty: self._write('item', bag, i, qty, self.catalog)))
        else:
            for item, count in self.data['bags'][bag]['quantities'].items():
                label = self.catalog.label('items', int(item))
                self._row(label, count, self._record_detail('items', int(item)), lambda i=item, c=count, label=label:
                          self._value(counted(label, c, 0, 99), lambda qty: self._legacy(
                              lambda d: self._legacy_quantity(d['bags'][bag], i, qty))))

    @staticmethod
    def _legacy_quantity(bag, item, qty):
        if qty:
            bag['quantities'][item] = qty
        else:
            bag['quantities'].pop(item, None)
            bag['order'] = [0 if i == int(item) else i for i in bag['order']]

    def _record_detail(self, kind, record_id):
        record = self.catalog.records(kind).get(record_id)
        return record.desc.replace('\n', ' ') if record else ''

    def _position(self):
        if not self.native:
            self._row('Saved map', self.catalog.map_label(self.data['map_id'], self.data['map_name_id']))
            self.description.set('Android map IDs are shown here. The raw suspend actor records remain available in Fields.')
            return
        meta = self.data['meta']
        map_id = meta['map']
        self._row('Saved map', self.catalog.map_label(map_id, meta.get('map_name_id')))
        for key, label in (('layer', 'Layer'), ('x', 'Tile X'), ('y', 'Tile Y'), ('direction', 'Travel direction'),
                           ('facing', 'Facing')):
            self._row(label, DIRECTIONS[meta[key]] if key in ('direction', 'facing') else meta[key])
        if 'map_entry' in self.data:
            mid, layer, x, y, direction, _mode = self.data['map_entry']['request']
            self._row('Recovery destination', self.catalog.map_label(mid))
            self._row('Destination layer', 'Map spawn' if layer == -1 else layer)
            self._row('Destination coordinates', f'{x}, {y}', DIRECTIONS[direction])
            self.description.set('The game completes a pending transition when this recovery save loads.')
        elif self.catalog.map_indices:
            self.description.set('Coordinates are zero-based tiles. Relocating sets the spawn position and leaves story progress as saved.')
            self._button('Change position…', lambda: self._run(self._position_dialog))
        else:
            self.description.set('Load the Android game data to select and validate a new position.')

    def _position_dialog(self):
        meta = self.data['meta']
        choices = self.catalog.map_choices
        if not choices:
            raise SaveEditError('No playable map records are available in the Android game data')
        initial_id = meta['map'] if any(k == meta['map'] for k, _ in choices) else choices[0][0]

        def spawn(map_id):
            if map_id == meta['map']:
                return tuple(meta[k] for k in ('layer', 'x', 'y', 'direction'))
            return self.catalog.map_record(map_id).spawn

        def select_map(map_id, variables):
            values = spawn(map_id)
            for var, v in zip(variables[1:], (*values[:3], DIRECTIONS[values[3]] if 0 <= values[3] < 8 else DIRECTIONS[0])):
                var.set(v)

        layer, x, y, direction = spawn(initial_id)
        controls = (choose('Map', initial_id, choices), counted('Layer', layer, 0, 15),
                    counted('Tile X', x, 0, 1023), counted('Tile Y', y, 0, 1023),
                    choose('Direction', direction, enumerate(DIRECTIONS)))
        self._dialog('Change position', controls, lambda *v: self._write('position', v, self.catalog),
                     on_first_choice=select_map)

    def _story(self):
        if not self.native:
            for key, label in (('story_bank', 'Story bank'), ('story_bank_max', 'Highest story bank')):
                self._row(label, self.data[key])
            self._row('Event timer (ticks)', self.data['event_vm']['timer_ticks'])
            self.description.set('Android event banks and variables are available in Fields.')
            return
        bank = self.data['bank']
        for key, label in (('base_page', 'Base event page'), ('page', 'Active event page'), ('story', 'Story bank'),
                           ('language', 'Language'), ('message_bank', 'Message bank')):
            value = bank[key]
            if key == 'language' and value < len(LANGUAGES):
                value = LANGUAGES[value]
            self._row(label, value)
        for kind, label in (('flags', 'Flag'), ('vars', 'Variable')):
            for number, pages, length in STORY_BANKS[kind]:
                for page in range(pages or 1):
                    values = [i for i, v in enumerate(story_entries(bank, kind, number, page)) if v]
                    details = ', '.join(str(i) for i in values)
                    location = f'{label} bank {number}' + (f' · Page {page}' if pages else '')
                    action = None
                    if 'map_entry' not in self.data:
                        action = lambda k=kind, n=number, p=page: self._story_dialog(k, n, p)
                    self._row(location, f'{len(values)} / {length} ' + ('set' if kind == 'flags' else 'nonzero'), details, action)
        if 'map_entry' in self.data:
            self.description.set('The pending transition uses the saved story state.')
        else:
            self.description.set('Event flags and variables use the original game’s zero-based indices. Double-click a bank to inspect or change an entry.')

    def _story_dialog(self, kind, bank, page):
        values = story_entries(self.data['bank'], kind, bank, page)
        choices = [(i, f'{i}  ·  {"Set" if v else "Clear"}' if kind == 'flags' else f'{i}  ·  {v}')
                   for i, v in enumerate(values)]
        value = choose('State', values[0], FLAG_CHOICES) if kind == 'flags' else counted('Value', values[0], -2**31, 2**31 - 1)
        self._dialog(f'{"Flag" if kind == "flags" else "Variable"} bank {bank}', (choose('Index', 0, choices), value),
                     lambda index, v: self._write('story', kind, bank, page, index, v),
                     on_first_choice=lambda i, variables: variables[1].set(FLAG_CHOICES[values[i]][1] if kind == 'flags' else values[i]))

    def _settings(self):
        if not self.native:
            for key, value in self.data['config'].items():
                self._row(key.replace('_', ' ').capitalize(), value)
            return
        meta = self.data['meta']
        self._row('Save type', 'Field recovery' if 'map_entry' in self.data else meta['kind'].capitalize())
        self._row('Engine version', meta['engine'])
        self._row('Saved at', display_time(meta['saved_at']))
        seconds = meta['frames'] // 30
        self._row('Play time', f'{seconds // 3600} h {seconds // 60 % 60} min {seconds % 60} sec')
        for key, percent in self.data['pers']['rates'].items():
            label = {'experience': 'Experience rate', 'gil': 'Gil rate', 'ap': 'AP rate'}[key]
            self._native_row(label, f'{percent}%', 'rate', (key,), counted(label, percent, 0, 100000))
        for key, value in self.data['pers']['config'].items():
            label = CONFIG_LABELS[key]
            if key in CONFIG_OPTIONS:
                choices = CONFIG_OPTIONS[key]
                control = choose(label, value, choices)
                display = dict(choices).get(value, str(value))
            else:
                control = counted(label, value, *CONFIG_BOUNDS[key])
                display = f'{value}%' if key.endswith('_volume') else value
            self._native_row(label, display, 'config', (key,), control)

    def _run(self, action):
        try:
            action()
        except (SaveEditError, OSError) as exc:
            messagebox.showerror('Save Editor', str(exc), parent=self)
            return False
        return True

    def _dialog(self, title, controls, apply, on_first_choice=None):
        top = tk.Toplevel(self)
        top.transient(self.winfo_toplevel())
        top.title(title)
        top.columnconfigure(1, weight=1)
        variables = []
        for row, control in enumerate(controls):
            ttk.Label(top, text=control.label).grid(row=row, column=0, padx=8, pady=5, sticky='w')
            choices = dict(control.choices)
            initial = choices.get(control.value, control.value)
            var = tk.StringVar(value=initial)
            variables.append(var)
            if choices:
                combo = ttk.Combobox(top, textvariable=var, values=tuple(choices.values()), width=44)
                entry = combo
                if len(choices) <= 12:
                    combo.configure(state='readonly')
                else:
                    def filter_choices(event, box=combo, val=var, labels=tuple(choices.values())):
                        if event.keysym not in ('Down', 'Up', 'Return', 'Escape', 'Tab'):
                            words = val.get().casefold().split()
                            box.configure(values=tuple(s for s in labels if all(w in s.casefold() for w in words)))
                    combo.bind('<KeyRelease>', filter_choices)
                    combo.configure(postcommand=lambda box=combo, val=var, labels=tuple(choices.values()):
                                    box.configure(values=labels) if val.get() in labels else None)
                if row == 0 and on_first_choice:
                    def selected(_event=None):
                        on_first_choice(controls[0].read(variables[0].get()), variables)
                    combo.bind('<<ComboboxSelected>>', selected)
            else:
                entry = ttk.Entry(top, textvariable=var, width=44)
                if row == 0:
                    entry.select_range(0, 'end')
            entry.grid(row=row, column=1, padx=8, pady=5, sticky='ew')
            if row == 0:
                entry.focus_set()

        def save(_event=None):
            if self._run(lambda: apply(*(c.read(v.get()) for c, v in zip(controls, variables)))):
                top.destroy()

        buttons = ttk.Frame(top)
        buttons.grid(row=len(controls), column=0, columnspan=2, sticky='e', padx=8, pady=8)
        ttk.Button(buttons, text='Cancel', command=top.destroy).pack(side='left', padx=(0, 5))
        ttk.Button(buttons, text='Apply', command=save).pack(side='left')
        top.bind('<Escape>', lambda _event: top.destroy())
        top.bind('<Return>', save)
        top.grab_set()
