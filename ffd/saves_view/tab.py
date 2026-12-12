"""Named and advanced editors for Android and FFSeraph saves."""
from __future__ import annotations

import copy
import json
import os
from functools import cached_property
from queue import Empty, SimpleQueue
from threading import Thread

from ..gui_stub import tk, ttk, filedialog, messagebox, ScrolledText
from ..gui_core.base import TabBase
from ..formats import android_save as AS
from ..formats import save_edit as E
from ..formats import ffseraph_save as FS
from ..services.assets import AssetSource, default_raw_dir
from .catalog import SaveCatalog
from .model import get_value
from .named import NamedSaveView

MONO = ('Consolas', 9)
NOTES = {
    'bonus_hp': 'ignored on load for members 1..23 (every member takes member 0\'s)',
    'bonus_mp': 'ignored on load for members 1..23 (every member takes member 0\'s)',
    'map_name_id': 'only the load menu reads this; GetGameData reads 0x2afb',
    'status': 'bit 1 loads as status bit 13',
    'play_ticks_k': 'thousands of ticks, 15 ticks per second',
    'story_bank': 'loaded into the scenario register; LoadData then picks the story bank',
    'bag_in_use': 'selects gil, bag and learned tables in use',
    'checksum_ok': 'recomputed on save',
}


def _path_str(path):
    return '.'.join(str(p) for p in path)


class SaveEditorTab(TabBase):
    LABEL = "Save Editor"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.file = None
        self.path = None
        self.slot = None
        self.view = None            # decoded dict of the current slot (working copy)
        self.dirty = False
        self._baseline = None
        self._checking_data = False
        self._data_check_job = None
        self._build()

    # ------------------------------------------------------------------ UI
    @cached_property
    def save_catalog(self):
        return SaveCatalog(AssetSource(self.data, default_raw_dir()))

    def on_data_change(self):
        self.__dict__.pop('save_catalog', None)
        if hasattr(self, 'named') and self.view is not None:
            self.named.refresh(self.view, self._native())

    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=4, pady=4)
        ttk.Button(bar, text='Open save.bin / .ffsave…', command=self.open_file).pack(side='left')
        ttk.Button(bar, text='Save as…', command=self.save_as).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='Save with backup', command=self.save_in_place).pack(side='left', padx=(6, 0))
        ttk.Separator(bar, orient='vertical').pack(side='left', fill='y', padx=8)
        self.copy_button = ttk.Button(bar, text='Copy slot to…', command=self.copy_slot)
        self.copy_button.pack(side='left')
        self.clear_button = ttk.Button(bar, text='Mark slot empty', command=self.clear_slot)
        self.clear_button.pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='Export JSON…', command=self.export_json).pack(side='left', padx=(6, 0))
        self.import_button = ttk.Button(bar, text='Import JSON…', command=self.import_json, state='disabled')
        self.import_button.pack(side='left', padx=(6, 0))
        self.path_var = tk.StringVar(value='No file open')
        ttk.Label(self, textvariable=self.path_var).pack(fill='x', padx=6, pady=(0, 4))
        actions = ttk.Frame(self)
        actions.pack(fill='x', padx=4, pady=(0, 4))
        self.check_button = ttk.Button(actions, text='Check game data folder…', command=self.check_game_data,
                                       state='disabled')
        self.check_button.pack(side='left')
        self.revert_button = ttk.Button(actions, text='Revert unsaved edits', command=self.revert,
                                        state='disabled')
        self.revert_button.pack(side='left', padx=(6, 0))

        pw = ttk.Panedwindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=4, pady=(0, 4))
        left = ttk.Frame(pw)
        self.slots = ttk.Treeview(left, columns=('state',), show='tree headings', selectmode='browse',
                                  height=16)
        self.slots.heading('#0', text='Slot')
        self.slots.heading('state', text='Summary')
        self.slots.column("#0", width=80, stretch=False)
        self.slots.column('state', width=195)
        self.slots.pack(fill='both', expand=True)
        self.slots.bind('<<TreeviewSelect>>', lambda _e: self._on_slot())
        pw.add(left, weight=1)

        right = ttk.Frame(pw)
        nb = ttk.Notebook(right)
        nb.pack(fill='both', expand=True)
        self.named = NamedSaveView(nb, self)
        nb.add(self.named, text='Save details')
        self.named.refresh(None, False)
        tf = ttk.Frame(nb)
        nb.add(tf, text='Fields')
        self.tree = ttk.Treeview(tf, columns=('value', 'note'), show='tree headings')
        self.tree.heading('#0', text='Field')
        self.tree.heading('value', text='Value (double-click to edit)')
        self.tree.heading('note', text='Note')
        self.tree.column('#0', width=260)
        self.tree.column('value', width=320)
        self.tree.column('note', width=360)
        ys = ttk.Scrollbar(tf, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side='left', fill='both', expand=True)
        ys.pack(side='left', fill='y')
        self.tree.bind('<<TreeviewOpen>>', self._on_open)
        self.tree.bind('<Double-1>', self._on_edit)
        jf = ttk.Frame(nb)
        nb.add(jf, text='JSON')
        jb = ttk.Frame(jf)
        jb.pack(fill='x')
        self.apply_button = ttk.Button(jb, text='Apply JSON to slot', command=self.apply_json_text, state='disabled')
        self.apply_button.pack(side='left')
        ttk.Button(jb, text='Reload from slot', command=self._fill_json).pack(side='left', padx=6)
        self.json_text = ScrolledText(jf, font=MONO, wrap='none')
        self.json_text.pack(fill='both', expand=True)
        pw.add(right, weight=4)
        self.status = tk.StringVar(value='Open a save.bin (the game\'s own file) or an FFSeraph .ffsave to begin.')
        ttk.Label(self, textvariable=self.status, anchor='w').pack(fill='x', padx=4, pady=(0, 4))

    # --------------------------------------------------------------- file
    def open_file(self, path=None):
        path = path or filedialog.askopenfilename(title='Open a save',
                                                  filetypes=[('Supported saves', ('*.ffsave', '*.bin')),
                                                             ('FFSeraph native save', '*.ffsave'),
                                                             ('Original Android save.bin', '*.bin'), ('All files', '*.*')])
        if not path:
            return
        if self.dirty and not messagebox.askyesno('Unsaved changes', 'Open another file and discard unsaved edits?', parent=self):
            return
        try:
            with open(path, 'rb') as fh:
                raw = fh.read()
            if raw.startswith(b'FFSERAPH_CHECKPOINT'):
                raise E.SaveEditError('This is an FFSeraph replay state. Open a native .ffsave from the game instead.')
            if raw.startswith(FS.MAGIC) or str(path).lower().endswith('.ffsave'):
                opened = FS.NativeSaveFile(raw)
            else:
                opened = E.SaveFile(raw)
        except (OSError, E.SaveEditError) as e:
            messagebox.showerror('Open failed', str(e))
            return
        self.file = opened
        self.path = os.path.abspath(path)
        self._baseline = raw
        self._sync_file_controls()
        h = self.file.header()
        for button in (self.copy_button, self.clear_button):
            button.configure(state='disabled' if self._native() else 'normal')
        self._fill_slots(preserve_selection=False)
        options = range(FS.NativeSaveFile.SLOTS if self._native() else E.FILE_SLOTS)
        last = h['last_slot']
        first = last if last in options and self.file.state(last) == 'ok' else next(
            (s for s in options if self.file.state(s) in ('ok', 'bad checksum')), 0)
        self.slot = None
        self.slots.selection_set(str(first))
        self.slots.focus(str(first))
        self._on_slot()

    def _fill_slots(self, preserve_selection=True):
        sel = self.slots.selection()
        self.slots.delete(*self.slots.get_children())
        native = self._native()
        for s in range(FS.NativeSaveFile.SLOTS if native else E.FILE_SLOTS):
            label = 'FFSeraph' if native else f'{s}' + (' (suspend)' if s == AS.SUSPEND_SLOT else '')
            self.slots.insert('', 'end', iid=str(s), text=label, values=(self.file.summary(s),))
        if preserve_selection and sel and self.slots.exists(sel[0]):
            self.slots.selection_set(sel)

    def _native(self):
        return isinstance(self.file, FS.NativeSaveFile)

    def _suspended(self):
        return self._native() and self.view is not None and any(k in self.view for k in ('session', 'field_resume'))

    def _sync_file_controls(self):
        self.dirty = self.file.data != self._baseline
        self.path_var.set(f'{self.path}' + ('  (unsaved edits)' if self.dirty else ''))
        self.revert_button.configure(state='normal' if self.dirty else 'disabled')
        self.check_button.configure(state='normal' if self._native() and not self._checking_data else 'disabled')

    def _write(self, path, *, in_place=False):
        backup = E.write_edited_file(path, self.file.data, original=self._baseline if in_place else None)
        self.path = path
        self._baseline = bytes(self.file.data)
        self._sync_file_controls()
        if backup:
            self.status.set(f'Saved to {path}. Previous version kept at {backup}.')
        else:
            self.status.set('The save is already up to date.' if in_place else f'Saved to {path}.')

    def save_as(self):
        if self.file is None:
            return
        ext = '.ffsave' if self._native() else '.bin'
        p = filedialog.asksaveasfilename(title='Save edited save as', defaultextension=ext,
                                         initialfile=os.path.basename(self.path or 'save' + ext))
        if p:
            try:
                if E.same_file(p, self.path):
                    return self.save_in_place()
                self._write(p)
            except (OSError, E.SaveEditError) as exc:
                messagebox.showerror('Save failed', str(exc), parent=self)

    def save_in_place(self):
        if self.file is None or not self.path:
            return
        if self.dirty and not messagebox.askyesno('Save', f'Overwrite {self.path}?\nThe previous version gets a new backup.',
                                                 parent=self):
            return
        try:
            self._write(self.path, in_place=True)
        except (OSError, E.SaveEditError) as exc:
            messagebox.showerror('Save failed', str(exc), parent=self)

    def revert(self):
        if self.dirty and messagebox.askyesno('Revert edits', 'Discard all unsaved edits to this file?', parent=self):
            self.file = type(self.file)(self._baseline)
            self._sync_file_controls()
            self._fill_slots()
            self._on_slot()

    def check_game_data(self):
        if not self._native() or self._checking_data:
            return
        folder = filedialog.askdirectory(title='Select the extracted FFSeraph game data folder', parent=self)
        if not folder:
            return
        opened = self.file
        expected = self.view['meta']['game_data']
        result = SimpleQueue()

        def scan():
            try:
                result.put(FS.replay_data_fingerprint(folder))
            except (OSError, E.SaveEditError) as exc:
                result.put(exc)

        def poll():
            self._data_check_job = None
            try:
                actual = result.get_nowait()
            except Empty:
                self._data_check_job = self.after(100, poll)
                return
            self._checking_data = False
            self._sync_file_controls()
            if self.file is not opened:
                return
            if isinstance(actual, Exception):
                self.status.set('Could not check game data.')
                messagebox.showerror('Game data check failed', str(actual), parent=self)
            else:
                matched = actual == expected
                self.status.set('Game data matches this save.' if matched else 'Game data differs from this save.')
                details = f'Save expects {expected:016x}\nSelected folder has {actual:016x}\n\n{folder}'
                if not matched:
                    details += '\n\nTry the extracted folder used when this save was created.'
                messagebox.showinfo(self.status.get(), details, parent=self)

        self._checking_data = True
        self._sync_file_controls()
        self.status.set('Checking game data…')
        Thread(target=scan, daemon=True).start()
        self._data_check_job = self.after(100, poll)

    def destroy(self):
        if self._data_check_job is not None:
            self.after_cancel(self._data_check_job)
        super().destroy()

    # ---------------------------------------------------------------- slots
    def _on_slot(self):
        sel = self.slots.selection()
        if not sel or self.file is None:
            return
        reset = self.slot != int(sel[0])
        self.slot = int(sel[0])
        st = self.file.state(self.slot)
        if st not in ('ok', 'bad checksum'):
            self.view = None
            self.apply_button.configure(state='disabled')
            self.import_button.configure(state='disabled')
            self.tree.delete(*self.tree.get_children())
            self.json_text.delete('1.0', 'end')
            self.named.refresh(None, self._native(), reset)
            self.status.set(f'slot {self.slot}: {st}')
            return
        self.view = self.file.decode(self.slot)
        for button in (self.apply_button, self.import_button):
            button.configure(state='disabled' if self._suspended() else 'normal')
        self._fill_tree()
        self._fill_json()
        self.named.refresh(self.view, self._native(), reset)
        if not self.dirty:
            self.status.set(self.file.summary(self.slot))

    def _named_saved(self):
        self.view = self.file.decode(self.slot)
        self._sync_file_controls()
        self._fill_tree()
        self._fill_json()
        self.named.refresh(self.view, self._native())
        self.slots.set(str(self.slot), 'state', self.file.summary(self.slot))
        self.status.set('Unsaved changes. Use Save as or Save with backup.' if self.dirty else self.file.summary(self.slot))

    def copy_slot(self):
        if self.file is None or self.slot is None:
            return
        if self._native():
            messagebox.showinfo('Copy slot', 'An FFSeraph .ffsave holds one game; use Save as… instead.')
            return
        dst = _ask_int(self, 'Copy slot', f'Copy slot {self.slot} to slot (0..14):')
        if dst is None:
            return
        try:
            self.file.copy_slot(self.slot, dst)
        except E.SaveEditError as e:
            messagebox.showerror('Copy failed', str(e))
            return
        self._sync_file_controls()
        self._fill_slots()
        self.status.set(f'copied slot {self.slot} to {dst} (not written yet)')

    def clear_slot(self):
        if self.file is None or self.slot is None:
            return
        if self._native():
            messagebox.showinfo('Mark empty', 'Not applicable to an FFSeraph .ffsave.')
            return
        if messagebox.askyesno('Mark empty', f'Mark slot {self.slot} empty (version byte 0)?'):
            self.file.clear_slot(self.slot)
            self._sync_file_controls()
            self._fill_slots()
            self._on_slot()

    # ----------------------------------------------------------------- tree
    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        self._paths = {}
        self._insert_children('', ())

    def _insert_children(self, parent, path):
        node = get_value(self.view, path)
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for k, v in items:
            p = path + (k,)
            label = str(k)
            if isinstance(v, (dict, list)) and not (isinstance(v, dict) and set(v) == {'hex'}):
                if path and path[0] == 'members' and len(path) == 1 and isinstance(v, dict):
                    nm = v.get('name', v.get('fields', {}).get('name'))
                    label = f"{k}  {nm if isinstance(nm, str) else ''}"
                iid = self.tree.insert(parent, 'end', text=label, values=(self._brief(v), ''))
                self.tree.insert(iid, 'end', text='…')          # lazy
            else:
                iid = self.tree.insert(parent, 'end', text=label,
                                       values=(json.dumps(v, ensure_ascii=True), '' if self._native() else NOTES.get(str(k), '')))
            self._paths[iid] = p

    @staticmethod
    def _brief(v):
        if isinstance(v, dict):
            return f'{{{len(v)}}}'
        if len(v) <= 12 and all(not isinstance(x, (dict, list)) for x in v):
            return json.dumps(v, ensure_ascii=False)
        return f'[{len(v)}]'

    def _on_open(self, _e):
        iid = self.tree.focus()
        kids = self.tree.get_children(iid)
        if len(kids) == 1 and self.tree.item(kids[0], 'text') == '…':
            self.tree.delete(kids[0])
            self._insert_children(iid, self._paths[iid])

    def _on_edit(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self._paths or self.view is None or self._suspended():
            return
        path = self._paths[iid]
        if path == ('checksum_ok',):
            return
        cur = get_value(self.view, path)
        text = _ask_text(self, _path_str(path), json.dumps(cur, ensure_ascii=False))
        if text is None:
            return
        try:
            val = json.loads(text)
        except json.JSONDecodeError:
            val = text
        self._apply_value(path, val, iid)

    def _apply_value(self, path, val, iid=None):
        new = copy.deepcopy(self.view)
        tgt = new
        for p in path[:-1]:
            tgt = tgt[p]
        tgt[path[-1]] = val
        try:
            self.file.encode(self.slot, new)
        except E.SaveEditError as e:
            messagebox.showerror('Invalid value', str(e))
            return
        self.view = self.file.decode(self.slot)
        self._sync_file_controls()
        if iid is not None and not isinstance(val, (dict, list)):
            self.tree.set(iid, 'value', json.dumps(get_value(self.view, path), ensure_ascii=True))
            if self._native() and path[-2:] == ('fields', 'hp'):
                status_path = path[:-1] + ('status',)
                for row, row_path in self._paths.items():
                    if row_path == status_path:
                        self.tree.set(row, 'value', str(get_value(self.view, status_path)))
                        break
        else:
            self._fill_tree()
        self._fill_json()
        self.named.refresh(self.view, self._native())
        self.slots.set(str(self.slot), 'state', self.file.summary(self.slot))
        note = ''
        if not self._native() and path[-1] in ('bonus_hp', 'bonus_mp') and path[:1] == ('members',) and path[1] != 0:
            note = ' — note: the game ignores this on load (it uses member 0\'s)'
        self.status.set(f'{_path_str(path)} = {json.dumps(val, ensure_ascii=False)} (not written yet){note}')

    # ----------------------------------------------------------------- JSON
    def _fill_json(self):
        self.json_text.delete('1.0', 'end')
        if self.view is not None:
            self.json_text.insert('1.0', json.dumps(self.view, ensure_ascii=True, indent=1))

    def apply_json_text(self):
        if self.view is None or self._suspended():
            return
        try:
            d = json.loads(self.json_text.get('1.0', 'end'))
            self.file.encode(self.slot, d)
        except (json.JSONDecodeError, E.SaveEditError) as e:
            messagebox.showerror('JSON not applied', str(e))
            return
        self._sync_file_controls()
        self._on_slot()
        self._fill_slots()

    def export_json(self):
        if self.view is None:
            return
        p = filedialog.asksaveasfilename(defaultextension='.json', initialfile=f'slot{self.slot}.json')
        if p:
            try:
                if E.same_file(p, self.path):
                    raise E.SaveEditError('Choose a different path for the JSON export.')
                text = json.dumps(self.view, ensure_ascii=True, indent=1)
                E.write_edited_file(p, text.encode('utf-8'))
                self.status.set(f'Exported JSON to {p}.')
            except (OSError, E.SaveEditError) as exc:
                messagebox.showerror('Export failed', str(exc), parent=self)

    def import_json(self):
        if self.view is None or self._suspended():
            return
        p = filedialog.askopenfilename(filetypes=[('JSON', '*.json')])
        if not p:
            return
        try:
            with open(p, encoding='utf-8') as fh:
                text = fh.read()
        except (OSError, UnicodeError) as exc:
            messagebox.showerror('Import failed', str(exc), parent=self)
            return
        self.json_text.delete('1.0', 'end')
        self.json_text.insert('1.0', text)
        self.apply_json_text()


def _ask_text(parent, title, initial):
    """A small modal entry dialog → str or None."""
    top = tk.Toplevel(parent)
    top.title(title)
    top.transient(parent.winfo_toplevel())
    var = tk.StringVar(value=initial)
    ttk.Label(top, text=title).pack(anchor='w', padx=8, pady=(8, 2))
    ent = ttk.Entry(top, textvariable=var, width=80)
    ent.pack(fill='x', padx=8)
    ent.focus_set()
    ent.select_range(0, 'end')
    out = {}

    def ok(_e=None):
        out['v'] = var.get()
        top.destroy()
    bb = ttk.Frame(top)
    bb.pack(fill='x', padx=8, pady=8)
    ttk.Button(bb, text='OK', command=ok).pack(side='right')
    ttk.Button(bb, text='Cancel', command=top.destroy).pack(side='right', padx=6)
    top.bind('<Return>', ok)
    top.bind('<Escape>', lambda _e: top.destroy())
    top.grab_set()
    parent.wait_window(top)
    return out.get('v')


def _ask_int(parent, title, prompt):
    v = _ask_text(parent, prompt, '')
    try:
        return int(v) if v not in (None, '') else None
    except ValueError:
        messagebox.showerror(title, f'{v!r} is not a number')
        return None
