"""Analysis views for the data analyzers that only had a command line:

* **Boot Data TOC** — the section table of a ``boot_data.dat`` (Android or Mobile) with the
  verified section labels (``ffd.boot.sections``) and a hex view of each section;
* **Job Learn Tables** — ``tools/job_progression.py``: jobs, their 20-level learn tables, who
  teaches each ability, the structural checks, and the JSON export;
* **BSC Checks** — ``tools/bsc_disasm.py`` on ``bsc.dat``: the corpus checks and the
  per-opcode census (World > Script Tools browses and steps single scripts);
* **Battle Census** — ``tools/battle_census.py`` with a section picker.

The tables call the tools' own functions in-process (``checks.tool_module``); the census
reports run the tool itself in the background.  Inputs are the user's own files: the paths
come from the proper OBB folder set under Tools > Tool Runner > Your files.  For the
in-process tables an empty path falls back to the OBB loaded in the workbench; the census
reports need the files on disk.
"""
from __future__ import annotations

import csv
import json
import os
from typing import Dict, Optional

from ..gui_stub import tk, ttk, filedialog, messagebox, ScrolledText
from ..gui_core.base import TabBase
from ..gui_core.helpers import hex_dump
from . import catalog as C
from .checks import tool_module
from .settings import DERIVED, shared
from .widgets import (BAD_FG, HINT_FG, MONO, OK_FG, LogPane, PathEntry, ProcessDriver,
                      in_background, tree_with_scroll)

LABELS = {'boot': 'boot_data.dat', 'bsc': 'bsc.dat', 'form': 'form.bin', 'msd': 'system_message.msd'}


def _data_of(app):
    return getattr(app, 'data', app)


class FilesBar(ttk.LabelFrame):
    """Path entries for some of the proper-OBB files (``settings.DERIVED`` keys)."""

    def __init__(self, parent, keys, settings, mem: Optional[dict] = None, optional=()):
        super().__init__(parent, text='Your files', padding=4)
        self.settings = settings
        self.keys = list(keys)
        self.entries: Dict[str, PathEntry] = {}
        mem = mem or {}
        self.columnconfigure(1, weight=1)
        for r, k in enumerate(self.keys):
            txt = LABELS.get(k, DERIVED[k][0]) + (' (optional)' if k in optional else '')
            ttk.Label(self, text=txt).grid(row=r, column=0, sticky='w', padx=(0, 6))
            pe = PathEntry(self, 'file', mem.get(k) or settings.derived(k), width=60)
            pe.grid(row=r, column=1, sticky='ew', pady=1)
            self.entries[k] = pe

    def values(self) -> Dict[str, str]:
        return {k: e.get() for k, e in self.entries.items()}

    def refill(self):
        for k, e in self.entries.items():
            if not e.get():
                e.set(self.settings.derived(k))


def read_input(path: str, name: str, data) -> Optional[bytes]:
    """The file at ``path``; with no path, ``name`` from the OBB loaded in the workbench."""
    if path:
        with open(path, 'rb') as fh:
            return fh.read()
    if data is not None and hasattr(data, 'in_obb'):
        return data.in_obb(name)
    return None


def _open_runner(app, key, values):
    from .tab import ToolRunnerTab
    if hasattr(app, 'open_view'):
        tr = app.open_view(ToolRunnerTab)
        if tr is not None:
            tr.select_tool(key, values)


# =================================================================================================
class BootDataTab(TabBase):
    LABEL = 'Boot Data TOC'
    WANTS_APP = True
    SOURCES = ('File', 'Loaded OBB (Android)', 'Loaded scratchpad (Mobile)')

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.boot: Optional[bytes] = None
        self.sections = []
        self.endian = 'le'
        top = ttk.Frame(self, padding=(6, 4))
        top.pack(fill='x')
        ttk.Label(top, text='Source').pack(side='left')
        self.src = tk.StringVar(value=self.SOURCES[0])
        cb = ttk.Combobox(top, textvariable=self.src, values=self.SOURCES, state='readonly', width=26)
        cb.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self._src_changed())
        self.path = PathEntry(top, 'file', self.settings.derived('boot'), width=50,
                              filetypes=[('boot_data', '*.dat'), ('All files', '*.*')])
        self.path.pack(side='left', fill='x', expand=True, padx=4)
        ttk.Label(top, text='Endian').pack(side='left')
        self.end_var = tk.StringVar(value='auto')
        ttk.Combobox(top, textvariable=self.end_var, values=('auto', 'le', 'be'), state='readonly',
                     width=5).pack(side='left', padx=4)
        ttk.Button(top, text='Load', command=self._load).pack(side='left')
        ttk.Button(top, text='Export TOC (CSV)…', command=self._export).pack(side='left', padx=4)
        self.info = ttk.Label(self, text='Load a boot_data.dat to see its section table.', foreground=HINT_FG)
        self.info.pack(anchor='w', padx=6)
        pw = ttk.Panedwindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=6, pady=4)
        fr, self.tree = tree_with_scroll(pw, ('i', 'start', 'end', 'size', 'label'),
                                         ('#', 'Start', 'End', 'Size', 'Section'), (40, 80, 80, 80, 380), height=20)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self._show())
        pw.add(fr, weight=2)
        right = ttk.Frame(pw)
        self.sec_lbl = ttk.Label(right, text='', foreground=HINT_FG)
        self.sec_lbl.pack(anchor='w')
        self.hex = ScrolledText(right, font=MONO, wrap='none', height=24)
        self.hex.pack(fill='both', expand=True)
        pw.add(right, weight=3)

    def _src_changed(self):
        state = 'normal' if self.src.get() == 'File' else 'disabled'
        for w in self.path.winfo_children():
            try:
                w.configure(state=state)
            except tk.TclError:
                pass

    def _load(self):
        from ..boot.sections import detect_boot_endian, parse_boot_toc
        src = self.src.get()
        try:
            if src == 'File':
                p = self.path.get()
                if not p:
                    raise FileNotFoundError('choose a boot_data.dat')
                with open(p, 'rb') as fh:
                    boot = fh.read()
                name = p
            elif src.startswith('Loaded OBB'):
                boot = self.data.boot_data_android()
                name = 'boot_data.dat from the loaded OBB / APK'
            else:
                boot = self.data.boot_data_mobile()
                name = 'boot_data.dat from a loaded scratchpad'
            if not boot:
                raise FileNotFoundError('no boot_data.dat in that source (File > Load …)')
        except OSError as exc:
            messagebox.showerror('Boot data', str(exc))
            return
        endian = self.end_var.get()
        endian = detect_boot_endian(boot) if endian == 'auto' else endian
        self.boot = boot
        self.sections, self.endian = parse_boot_toc(boot, endian)
        self._fill(name)

    def _fill(self, name):
        from ..boot.sections import boot_section_label
        self.tree.delete(*self.tree.get_children())
        for i, (a, b) in enumerate(self.sections):
            self.tree.insert('', 'end', iid=str(i), values=(i, f'0x{a:x}', f'0x{b:x}', f'{b - a:,}',
                                                            boot_section_label(i, self.endian)))
        plat = 'little-endian (Android)' if self.endian == 'le' else 'big-endian (Mobile)'
        self.info.configure(text=f'{name}  ·  {len(self.boot):,} bytes  ·  {plat}  ·  {len(self.sections)} sections',
                            foreground='')
        self.hex.delete('1.0', 'end')
        self.sec_lbl.configure(text='')

    def _show(self):
        s = self.tree.selection()
        if not s or self.boot is None:
            return
        i = int(s[0])
        a, b = self.sections[i]
        body = self.boot[a:b]
        shown = body[:0x2000]
        self.sec_lbl.configure(text=f'section {i}: {len(body):,} bytes'
                                    + ('' if len(shown) == len(body) else f' (first {len(shown):,} shown)'))
        self.hex.delete('1.0', 'end')
        self.hex.insert('1.0', hex_dump(shown))

    def _export(self):
        if not self.sections:
            messagebox.showinfo('Export', 'Load a boot_data.dat first.')
            return
        from ..boot.sections import boot_section_label
        p = filedialog.asksaveasfilename(title='Export TOC', defaultextension='.csv',
                                         filetypes=[('CSV', '*.csv'), ('All files', '*.*')])
        if not p:
            return
        with open(p, 'w', newline='', encoding='utf-8') as fh:
            w = csv.writer(fh)
            w.writerow(['section', 'start', 'end', 'size', 'label'])
            for i, (a, b) in enumerate(self.sections):
                w.writerow([i, a, b, b - a, boot_section_label(i, self.endian)])


# =================================================================================================
class JobTablesTab(TabBase):
    LABEL = 'Job Learn Tables'
    WANTS_APP = True
    MEM = 'view:jobs'

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.settings.add_listener(lambda: self.files.refill())
        mem = self.settings.remembered(self.MEM)
        self.loaded = None
        self.files = FilesBar(self, ('boot', 'msd'), self.settings, mem, optional=('msd',))
        self.files.pack(fill='x', padx=6, pady=4)
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6)
        from ..text.system_message import LANGUAGES
        ttk.Label(bar, text='Names in').pack(side='left')
        self.lang = tk.StringVar(value=mem.get('lang', 'en'))
        ttk.Combobox(bar, textvariable=self.lang, values=LANGUAGES, state='readonly', width=6).pack(side='left', padx=4)
        ttk.Button(bar, text='Load', command=self._load).pack(side='left', padx=4)
        ttk.Button(bar, text='Export JSON…', command=self._export).pack(side='left')
        self.info = ttk.Label(bar, text='Reads your boot_data.dat; names from system_message.msd.',
                              foreground=HINT_FG)
        self.info.pack(side='left', padx=8)
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=6, pady=4)
        # jobs
        jf = ttk.Frame(nb)
        nb.add(jf, text='Jobs')
        pw = ttk.Panedwindow(jf, orient='horizontal')
        pw.pack(fill='both', expand=True)
        fr, self.jobs = tree_with_scroll(pw, ('id', 'name', 'ap', 'order'), ('#', 'Job', 'AP', 'Menu'),
                                         (40, 170, 40, 50), height=22)
        self.jobs.bind('<<TreeviewSelect>>', lambda e: self._show_job())
        pw.add(fr, weight=1)
        right = ttk.Frame(pw)
        pw.add(right, weight=3)
        self.job_info = ttk.Label(right, text='', justify='left', wraplength=700)
        self.job_info.pack(anchor='w')
        fr2, self.learn = tree_with_scroll(right, ('lv', 'ap', 'total', 'kind', 'entry'),
                                           ('Lv', 'AP', 'Total AP', 'Kind', 'Learns'), (40, 60, 70, 70, 360), height=20)
        fr2.pack(fill='both', expand=True)
        # who teaches
        wf = ttk.Frame(nb)
        nb.add(wf, text='Who teaches')
        fr3, self.who = tree_with_scroll(wf, ('id', 'name', 'cost', 'command', 'learn', 'innate'),
                                         ('#', 'Ability', 'Cost', 'Command', 'Learned by', 'Innate on'),
                                         (40, 170, 40, 160, 260, 160), height=24)
        fr3.pack(fill='both', expand=True)
        # validate
        vf = ttk.Frame(nb)
        nb.add(vf, text='Checks')
        self.verdict = ttk.Label(vf, text='', font=('TkDefaultFont', 10, 'bold'))
        self.verdict.pack(anchor='w', pady=2)
        fr4, self.checks = tree_with_scroll(vf, ('res', 'check', 'detail'), ('Result', 'Check', 'Detail'),
                                            (60, 420, 420), height=22)
        self.checks.tag_configure('fail', foreground=BAD_FG)
        self.checks.tag_configure('pass', foreground=OK_FG)
        fr4.pack(fill='both', expand=True)

    def _load(self):
        v = self.files.values()
        lang = self.lang.get()
        self.settings.remember(self.MEM, {**v, 'lang': lang})
        self.settings.save()
        data = self.data

        def work():
            jp = tool_module('job_progression')
            boot = read_input(v['boot'], 'boot_data.dat', data)
            if not boot:
                raise FileNotFoundError('no boot_data.dat (set the path, or load the OBB)')
            msd = read_input(v['msd'], 'system_message.msd', data)
            jobs, defs, cmds, magic = jp.load(boot)
            names = jp.Names(msd, lang)
            return jp, jobs, defs, cmds, magic, names, bool(msd)

        self.info.configure(text='Reading…', foreground=HINT_FG)
        in_background(self, work, self._loaded)

    def _loaded(self, res, err):
        if err is not None:
            self.info.configure(text=f'{type(err).__name__}: {err}', foreground=BAD_FG)
            return
        jp, jobs, defs, cmds, magic, names, have_names = res
        self.loaded = res
        self.info.configure(text=f'{len(jobs)} jobs · {len(defs)} abilities · {len(cmds)} commands'
                                 + ('' if have_names else ' · no system_message.msd: internal names'),
                            foreground='')
        self.jobs.delete(*self.jobs.get_children())
        for j in jobs:
            self.jobs.insert('', 'end', iid=str(j.id), values=(j.id, names.get('Job', j.id, j.name),
                                                               'yes' if j.ap_enabled else '', j.menu_order))
        self.who.delete(*self.who.get_children())
        src, innate = jp.ability_sources(jobs, defs)
        for d in defs:
            cmd = f'{d.command} {names.get("CommandAbility", d.command)}' if d.command else ''
            where = ', '.join(f'{names.get("Job", j)} Lv{lv}' for j, lv in src.get(d.id, []))
            inn = ', '.join(names.get('Job', j) for j in innate.get(d.id, []))
            self.who.insert('', 'end', values=(d.id, names.get('PassiveAbility', d.id, d.name), d.cost, cmd, where, inn))
        self.checks.delete(*self.checks.get_children())
        res = jp.validate(jobs, defs, cmds, magic)
        bad = 0
        for name, ok, detail in res:
            bad += not ok
            self.checks.insert('', 'end', values=('PASS' if ok else 'FAIL', name, '' if ok else str(detail)),
                               tags=('pass' if ok else 'fail',))
        self.verdict.configure(text=f'{len(res) - bad} of {len(res)} checks pass',
                               foreground=OK_FG if not bad else BAD_FG)
        if jobs:
            self.jobs.selection_set(str(jobs[0].id))

    def _show_job(self):
        s = self.jobs.selection()
        if not s or self.loaded is None:
            return
        jp, jobs, defs, cmds, magic, names, _ = self.loaded
        j = next((x for x in jobs if x.id == int(s[0])), None)
        if j is None:
            return
        P = jp.P
        inn = ', '.join(names.get('PassiveAbility', a, defs[a].name if a < len(defs) else '?') for a in j.innate if a)
        side = {1: 'Light', 2: 'Dark', 3: 'both'}.get(j.side_mask, str(j.side_mask))
        lines = [f'{names.get("Job", j.id, j.name)}  ·  side {side}  ·  flags 0x{j.flags:02x}  ·  '
                 f'base slots {j.base_slots}  ·  equip class {j.equip_class}  ·  growth {list(j.growth)}',
                 f'innate: {inn or "-"}']
        if j.ap_enabled:
            m = P.MemberProgress(job=j.id)
            m.job_levels[j.id] = 20
            lines.append(f'slots at master: {P.slot_capacity(j, m)} (gains at Lv{j.slot_levels()})')
        self.job_info.configure(text='\n'.join(lines))
        self.learn.delete(*self.learn.get_children())
        if not any(e.threshold or e.kind for e in j.learn):
            return
        cum = j.cumulative_ap()
        for k, e in enumerate(j.learn):
            self.learn.insert('', 'end', values=(k + 1, e.threshold, cum[k], jp.KIND.get(e.kind, e.kind),
                                                 jp.entry_name(e, defs, names)))

    def _export(self):
        if self.loaded is None:
            messagebox.showinfo('Export', 'Load first.')
            return
        jp, jobs, _defs, _cmds, _magic, names, _ = self.loaded
        p = filedialog.asksaveasfilename(title='Export job tables', defaultextension='.json',
                                         filetypes=[('JSON', '*.json'), ('All files', '*.*')])
        if p:
            with open(p, 'w', encoding='utf-8') as fh:
                json.dump(jp.json_data(jobs, names), fh, ensure_ascii=False, indent=1)


# =================================================================================================
SPECIAL_OPS = ((0x09, 'IF (grouped by condition)'), (0x65, 'ACTION_RANDOM'), (0x6E, 'ATTACK (grouped by sub-op)'))


def census_ops():
    from ..bsc.opcodes import OPCODES
    ops = dict(SPECIAL_OPS)
    for op, spec in OPCODES.items():
        ops.setdefault(op, spec.name)
    return [f'0x{op:02x}  {name}' for op, name in sorted(ops.items())]


class BscChecksTab(TabBase):
    LABEL = 'BSC Checks'
    WANTS_APP = True
    MEM = 'view:bsc'

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.settings.add_listener(lambda: self.files.refill())
        mem = self.settings.remembered(self.MEM)
        self.files = FilesBar(self, ('bsc', 'msd', 'boot', 'form'), self.settings, mem,
                              optional=('msd', 'boot', 'form'))
        self.files.pack(fill='x', padx=6, pady=4)
        ttk.Label(self, text='Browse and step single scripts in World > Script Tools.',
                  foreground=HINT_FG).pack(anchor='w', padx=6)
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=6, pady=4)
        vf = ttk.Frame(nb, padding=4)
        nb.add(vf, text='Corpus checks')
        vb = ttk.Frame(vf)
        vb.pack(fill='x')
        ttk.Button(vb, text='Run checks', command=self._validate).pack(side='left')
        self.verdict = ttk.Label(vb, text='', font=('TkDefaultFont', 10, 'bold'))
        self.verdict.pack(side='left', padx=8)
        fr, self.checks = tree_with_scroll(vf, ('res', 'check', 'detail'), ('Result', 'Check', 'Detail'),
                                           (60, 380, 460), height=14)
        self.checks.tag_configure('fail', foreground=BAD_FG)
        self.checks.tag_configure('pass', foreground=OK_FG)
        fr.pack(fill='both', expand=True, pady=4)
        cf = ttk.Frame(nb, padding=4)
        nb.add(cf, text='Opcode census')
        cb = ttk.Frame(cf)
        cb.pack(fill='x')
        ttk.Label(cb, text='Who uses').pack(side='left')
        self.op = tk.StringVar(value=mem.get('op', '0x6e  ATTACK (grouped by sub-op)'))
        ttk.Combobox(cb, textvariable=self.op, values=census_ops(), state='readonly', width=40).pack(side='left', padx=4)
        self.run_btn = ttk.Button(cb, text='Run census', command=self._census)
        self.run_btn.pack(side='left')
        ttk.Button(cb, text='Show in Tool Runner', command=self._runner).pack(side='right')
        ttk.Label(cf, text='Owners (monsters, spells, commands, formations) need boot_data.dat and form.bin.',
                  foreground=HINT_FG).pack(anchor='w')
        self.log = LogPane(cf, height=18)
        self.log.pack(fill='both', expand=True)
        self.driver = ProcessDriver(self, self.log, lambda r: self.run_btn.configure(state='disabled' if r else 'normal'))

    def _remember(self):
        self.settings.remember(self.MEM, {**self.files.values(), 'op': self.op.get()})
        self.settings.save()

    def _validate(self):
        self._remember()
        path = self.files.values()['bsc']
        data = self.data

        def work():
            from ..bsc import parse_bsc
            raw = read_input(path, 'bsc.dat', data)
            if not raw:
                raise FileNotFoundError('no bsc.dat (set the path, or load the OBB)')
            return tool_module('bsc_disasm').validate(parse_bsc(raw))

        self.verdict.configure(text='Checking…', foreground=HINT_FG)
        in_background(self, work, self._validated)

    def _validated(self, res, err):
        self.checks.delete(*self.checks.get_children())
        if err is not None:
            self.verdict.configure(text=f'{type(err).__name__}: {err}', foreground=BAD_FG)
            return
        bad = 0
        for name, ok, detail in res:
            bad += not ok
            self.checks.insert('', 'end', values=('PASS' if ok else 'FAIL', name, detail),
                               tags=('pass' if ok else 'fail',))
        self.verdict.configure(text=f'{len(res) - bad} of {len(res)} checks pass',
                               foreground=OK_FG if not bad else BAD_FG)

    def _values(self):
        v = self.files.values()
        return {'bsc': v['bsc'], 'msd': v['msd'], 'boot': v['boot'], 'form': v['form'],
                'census': self.op.get().split()[0]}

    def _census(self):
        v = self._values()
        if not v['bsc'] or not os.path.isfile(v['bsc']):
            messagebox.showerror('Census', 'The census reads bsc.dat from a file: set its path.')
            return
        self._remember()
        argv = ['--census', v['census'], '--bsc', v['bsc']]
        for k in ('msd', 'boot', 'form'):
            if v[k]:
                argv += [f'--{k}', v[k]]
        tool = C.by_key(C.TOOLS)['tools/bsc_disasm.py']
        cmd = tool.command(argv)
        self.log.clear()
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd))

    def _runner(self):
        _open_runner(self.app, 'tools/bsc_disasm.py', self._values())


# =================================================================================================
class BattleCensusTab(TabBase):
    LABEL = 'Battle Census'
    WANTS_APP = True
    MEM = 'view:census'
    SECTIONS = (('counter', 'counter hooks (bank-0 hook 1)'),
                ('flags', 'reaction / escape flag sites in bsc.dat'),
                ('abilities', 'abilities / equipment feeding the reaction modifiers'),
                ('magic', 'reflect / Runic / special spells'),
                ('items', 'item use flags in battle'),
                ('escape', 'escape: forbidden / forced, fleeing, Flee commands'))

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.settings.add_listener(lambda: self.files.refill())
        mem = self.settings.remembered(self.MEM)
        ttk.Label(self, text='What retail FFD uses of the reaction / escape engine (counts, ids and names only).',
                  foreground=HINT_FG).pack(anchor='w', padx=6, pady=(4, 0))
        self.files = FilesBar(self, ('boot', 'bsc', 'form', 'msd'), self.settings, mem, optional=('form', 'msd'))
        self.files.pack(fill='x', padx=6, pady=4)
        sf = ttk.LabelFrame(self, text='Sections', padding=4)
        sf.pack(fill='x', padx=6)
        labels = dict(self.SECTIONS)
        try:                                           # the tool's own list, so a new section shows up
            keys = list(tool_module('battle_census').SECTIONS)
        except Exception:
            keys = list(labels)
        chosen = set(mem.get('sections') or keys)
        self.sec_vars = {}
        for i, k in enumerate(keys):
            label = labels.get(k, '')
            v = tk.BooleanVar(value=k in chosen)
            ttk.Checkbutton(sf, text=f'{k} — {label}' if label else k, variable=v).grid(row=i // 2, column=i % 2, sticky='w', padx=4)
            self.sec_vars[k] = v
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=6, pady=4)
        self.run_btn = ttk.Button(bar, text='Run census', command=self._run)
        self.run_btn.pack(side='left')
        self.stop_btn = ttk.Button(bar, text='Stop', command=lambda: self.driver.stop(), state='disabled')
        self.stop_btn.pack(side='left', padx=4)
        ttk.Button(bar, text='Show in Tool Runner', command=lambda: _open_runner(
            self.app, 'tools/battle_census.py', self._values())).pack(side='right')
        self.log = LogPane(self, height=20)
        self.log.pack(fill='both', expand=True, padx=6, pady=(0, 4))
        self.driver = ProcessDriver(self, self.log, self._on_running)

    def _values(self):
        v = self.files.values()
        v['section'] = ','.join(k for k, var in self.sec_vars.items() if var.get())
        return v

    def _run(self):
        v = self._values()
        missing = [LABELS[k] for k in ('boot', 'bsc') if not v[k] or not os.path.isfile(v[k])]
        if missing:
            messagebox.showerror('Battle census', 'Set the path of ' + ' and '.join(missing) + '.')
            return
        if not v['section']:
            messagebox.showerror('Battle census', 'Tick at least one section.')
            return
        self.settings.remember(self.MEM, {**self.files.values(), 'sections': v['section'].split(',')})
        self.settings.save()
        argv = []
        for k in ('boot', 'bsc', 'form', 'msd'):
            if v[k]:
                argv += [f'--{k}', v[k]]
        argv += ['--section', v['section']]
        tool = C.by_key(C.TOOLS)['tools/battle_census.py']
        cmd = tool.command(argv)
        self.log.clear()
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd))

    def _on_running(self, running):
        self.run_btn.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')
