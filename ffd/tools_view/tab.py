"""Tools > Tool Runner: every command-line tool of FFOracle in one place.

Pick a tool on the left; its options are read from the tool itself (``introspect``) and laid
out as a form, so a new option or a new ``tools/*.py`` appears here without changes.  Run
starts the tool in the background on the workbench's own Python and streams its output; Stop
ends it.  Requirements are checked first: missing Python packages can be installed with one
click (after confirmation), the user's own files are pointed to under *Your files*.
"""
from __future__ import annotations

from typing import Dict, Optional

from ..gui_stub import tk, ttk, messagebox
from ..gui_core.base import TabBase
from ..gui_core.helpers import open_in_default_app
from . import catalog as C
from . import deps as D
from . import forms as F
from .runner import describe
from .settings import PATHS, shared
from .widgets import (BAD_FG, HINT_FG, OK_FG, FormFrame, LogPane, PathEntry, ProcessDriver,
                      ScrollFrame, in_background)


def _data_of(app):
    return getattr(app, 'data', app)


class PathsPanel(ttk.LabelFrame):
    """The user's own files the tools look for (saved in the toolkit config)."""

    def __init__(self, parent, settings):
        super().__init__(parent, text='Your files', padding=4)
        self.settings = settings
        self.entries: Dict[str, PathEntry] = {}
        self.columnconfigure(0, weight=1)
        r = 0
        for key, label, kind, env, _default in PATHS:
            ttk.Label(self, text=label + (f'  ({env})' if env else ''), foreground=HINT_FG).grid(
                row=r, column=0, sticky='w')
            pe = PathEntry(self, kind, settings.paths.get(key, ''), width=28, title=label)
            pe.grid(row=r + 1, column=0, sticky='ew', pady=(0, 3))
            self.entries[key] = pe
            r += 2
        bar = ttk.Frame(self)
        bar.grid(row=r, column=0, sticky='ew')
        ttk.Button(bar, text='Save', command=self.save).pack(side='left')
        self.found = ttk.Label(self, text='', foreground=HINT_FG, wraplength=250, justify='left')
        self.found.grid(row=r + 1, column=0, sticky='w')
        self.refresh()

    def save(self):
        self.settings.set_paths({k: e.get() for k, e in self.entries.items()})
        self.refresh()

    def refresh(self):
        lines = []
        for key, label, *_ in PATHS:
            if not self.entries[key].get():
                v = self.settings.path(key)
                lines.append(f'{label}: ' + (v if v else 'not found'))
        self.found.configure(text=('Empty fields use:\n' + '\n'.join(lines)) if lines else '')


class ToolRunnerTab(TabBase):
    LABEL = 'Tool Runner'
    WANTS_APP = True

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.settings.add_listener(self._on_settings)
        self.tools = C.discover()
        self.by_key = C.by_key(self.tools)
        self.specs: Dict[str, dict] = {}
        self.cur: Optional[C.Tool] = None
        self.form_top: Optional[FormFrame] = None
        self.form_sub: Optional[FormFrame] = None
        self._pending: Dict[str, dict] = {}
        self._build()
        self._fill_tree()

    # ---- layout --------------------------------------------------------------------------
    def _build(self):
        pw = ttk.Panedwindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True)
        left = ttk.Notebook(pw)
        pw.add(left, weight=0)
        tools = ttk.Frame(left, padding=4)
        left.add(tools, text='Tools')
        self.filter_var = tk.StringVar()
        fe = ttk.Entry(tools, textvariable=self.filter_var)
        fe.pack(fill='x')
        self.filter_var.trace_add('write', lambda *_: self._fill_tree())
        ttk.Label(tools, text='✓ ready   ✗n  n requirements missing', foreground=HINT_FG).pack(side='bottom', anchor='w')
        tf = ttk.Frame(tools)
        tf.pack(fill='both', expand=True, pady=4)
        self.tree = ttk.Treeview(tf, columns=('state',), show='tree', selectmode='browse', height=18)
        self.tree.column('#0', width=220)
        self.tree.column('state', width=40, anchor='center')
        self.tree.tag_configure('missing', foreground=BAD_FG)
        sb = ttk.Scrollbar(tf, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.tree.bind('<<TreeviewSelect>>', self._on_select)
        files = ttk.Frame(left, padding=4)
        left.add(files, text='Your files')
        self.paths = PathsPanel(files, self.settings)
        self.paths.pack(fill='x')

        right = ttk.Panedwindow(pw, orient='vertical')
        pw.add(right, weight=1)
        top = ttk.Frame(right, padding=(6, 4))
        right.add(top, weight=3)
        self.title_lbl = ttk.Label(top, text='Choose a tool', font=('TkDefaultFont', 11, 'bold'))
        self.title_lbl.pack(anchor='w')
        self.summary_lbl = ttk.Label(top, text='Every command-line tool of FFOracle. Options are read '
                                               'from the tool itself.', wraplength=760, justify='left')
        self.summary_lbl.pack(anchor='w')
        self.notes_lbl = ttk.Label(top, text='', foreground=HINT_FG, wraplength=760, justify='left')
        self.notes_lbl.pack(anchor='w')
        self.req = ttk.Frame(top)
        self.req.pack(fill='x', pady=(4, 2))
        # the command and the buttons stay visible however tall the form is
        btns = ttk.Frame(top)
        btns.pack(side='bottom', fill='x', pady=(2, 0))
        self.run_btn = ttk.Button(btns, text='Run', command=self._run, state='disabled')
        self.run_btn.pack(side='left')
        self.stop_btn = ttk.Button(btns, text='Stop', command=self._stop, state='disabled')
        self.stop_btn.pack(side='left', padx=4)
        self.open_btn = ttk.Button(btns, text='Open output folder', command=self._open_output, state='disabled')
        self.open_btn.pack(side='left')
        ttk.Button(btns, text='Reset form', command=self._reset).pack(side='right')
        ttk.Button(btns, text='Read options again', command=self._redescribe).pack(side='right', padx=4)
        self.err_lbl = ttk.Label(top, text='', foreground=BAD_FG, wraplength=760, justify='left')
        self.err_lbl.pack(side='bottom', anchor='w')
        cmdrow = ttk.Frame(top)
        cmdrow.pack(side='bottom', fill='x', pady=(4, 0))
        ttk.Label(cmdrow, text='Command:').pack(side='left')
        self.cmd_var = tk.StringVar()
        ttk.Entry(cmdrow, textvariable=self.cmd_var, state='readonly').pack(side='left', fill='x', expand=True, padx=4)
        ttk.Button(cmdrow, text='Copy', command=self._copy).pack(side='left')
        subrow = ttk.Frame(top)
        subrow.pack(fill='x', pady=2)
        self.sub_lbl = ttk.Label(subrow, text='Subcommand:')
        self.sub_var = tk.StringVar()
        self.sub_cb = ttk.Combobox(subrow, textvariable=self.sub_var, state='readonly', width=22)
        self.sub_cb.bind('<<ComboboxSelected>>', lambda e: self._build_sub())
        self.sub_help = ttk.Label(subrow, text='', foreground=HINT_FG)
        self._subrow = subrow
        self.form = ScrollFrame(top)
        self.form.pack(fill='both', expand=True, pady=2)
        self.log = LogPane(right, height=12)
        right.add(self.log, weight=2)
        self.driver = ProcessDriver(self, self.log, self._on_running)

    # ---- tree ------------------------------------------------------------------------------
    def _tool_state(self, t: C.Tool):
        res = D.check(t.deps, self.settings)
        missing = [d.title for d, ok, _ in res if not ok]
        return ('✓' if not missing else f'✗{len(missing)}'), missing

    def _fill_tree(self):
        q = self.filter_var.get().strip().lower() if hasattr(self, 'filter_var') else ''
        sel = self.cur.key if self.cur else None
        self.tree.delete(*self.tree.get_children())
        for g in C.GROUPS:
            items = [t for t in self.tools if t.group == g
                     and (not q or q in t.title.lower() or q in t.key.lower() or q in t.summary.lower())]
            if not items:
                continue
            gid = 'g:' + g
            self.tree.insert('', 'end', iid=gid, text=g, open=True)
            for t in items:
                state, missing = self._tool_state(t)
                self.tree.insert(gid, 'end', iid='t:' + t.key, text=t.title, values=(state,),
                                 tags=('missing',) if missing else ())
        if sel and self.tree.exists('t:' + sel):
            self.tree.selection_set('t:' + sel)

    def _on_select(self, _e=None):
        s = self.tree.selection()
        if not s or not s[0].startswith('t:'):
            return
        t = self.by_key.get(s[0][2:])
        if t is not None and t is not self.cur:
            self.show_tool(t)

    # ---- public: other views jump here -------------------------------------------------------
    def select_tool(self, key: str, values: Optional[dict] = None, sub: Optional[str] = None,
                    sub_values: Optional[dict] = None):
        """Show tool ``key`` with the given form values (e.g. from a dedicated view)."""
        t = self.by_key.get(key)
        if t is None:
            return
        self._pending[key] = {'top': values or {}, 'sub': sub, 'subs': {sub: sub_values or {}} if sub else {}}
        self.filter_var.set('')
        if self.tree.exists('t:' + key):
            self.tree.selection_set('t:' + key)
            self.tree.see('t:' + key)
        self.show_tool(t)

    # ---- tool display ----------------------------------------------------------------------
    def show_tool(self, t: C.Tool):
        self.cur = t
        self.title_lbl.configure(text=t.title)
        self.summary_lbl.configure(text=t.summary)
        self.notes_lbl.configure(text=t.notes)
        self.form.reset()
        self.form_top = self.form_sub = None
        self._subrow_hide()
        self.cmd_var.set('')
        self.err_lbl.configure(text='')
        self._show_reqs()
        spec = t.spec or self.specs.get(t.key)
        if spec is not None:
            self._build_form(t, spec)
            return
        ttk.Label(self.form.inner, text='Reading the options from the tool…', foreground=HINT_FG).pack(anchor='w')
        self.run_btn.configure(state='disabled')
        env = self.settings.env()
        in_background(self, lambda: describe(t.target, env=env),
                      lambda spec, err, t=t: self._described(t, spec, err))

    def _described(self, t, spec, err):
        if err is not None:
            spec = {'error': f'{type(err).__name__}: {err}'}
        self.specs[t.key] = spec
        if self.cur is t:
            self.form.reset()
            self._build_form(t, spec)

    def _redescribe(self):
        if self.cur is not None and not self.cur.spec:
            self.specs.pop(self.cur.key, None)
            t, self.cur = self.cur, None
            self.show_tool(t)

    def _build_form(self, t: C.Tool, spec: dict):
        if 'error' in spec:
            ttk.Label(self.form.inner, text='Could not read the options:\n' + spec['error'],
                      foreground=BAD_FG, wraplength=700, justify='left').pack(anchor='w')
            self.run_btn.configure(state='disabled')
            return
        mem = self._pending.pop(t.key, None) or self.settings.remembered(t.key)
        desc = (spec.get('description') or '').strip()
        if desc and not t.spec:
            first = desc.split('\n\n')[0]
            more = desc[len(first):].strip()
            box = ttk.Frame(self.form.inner)
            box.pack(fill='x', anchor='w')
            ttk.Label(box, text=' '.join(first.replace('``', '').split()), wraplength=720, justify='left',
                      foreground=HINT_FG).pack(anchor='w')
            if more:
                self._about = more
                ttk.Button(box, text='More about this tool…', command=self._show_about).pack(anchor='w', pady=2)
        top_fields = F.fields(spec)
        hint = self._hint
        if top_fields:
            ttk.Label(self.form.inner, text='Options', font=('TkDefaultFont', 9, 'bold')).pack(anchor='w', pady=(6, 2))
            self.form_top = FormFrame(self.form.inner, top_fields, mem.get('top'), hint, self._update_preview)
            self.form_top.pack(fill='x', anchor='w')
        subs = F.subcommands(spec)
        if subs:
            names = list(subs)
            self.sub_cb.configure(values=names)
            want = mem.get('sub') if mem.get('sub') in subs else names[0]
            self.sub_var.set(want)
            self._subrow_show()
            self._sub_mem = mem.get('subs') or {}
            self._subhost = ttk.Frame(self.form.inner)
            self._subhost.pack(fill='x', anchor='w')
            self._build_sub()
        else:
            self._update_preview()
        self.run_btn.configure(state='normal')

    def _hint(self, f):
        eager = self.cur is not None and self.cur.group in ('Analyzers', 'Bake & packaging')
        return F.hint_value(f, self.settings.path, eager)

    def _subrow_show(self):
        self.sub_lbl.pack(side='left')
        self.sub_cb.pack(side='left', padx=4)
        self.sub_help.pack(side='left')

    def _subrow_hide(self):
        for w in (self.sub_lbl, self.sub_cb, self.sub_help):
            w.pack_forget()
        self.sub_var.set('')

    def _cur_spec(self):
        if self.cur is None:
            return None
        return self.cur.spec or self.specs.get(self.cur.key)

    def _build_sub(self):
        spec = self._cur_spec()
        sub = self.sub_var.get()
        if spec is None or not sub:
            return
        for c in self._subhost.winfo_children():
            c.destroy()
        sspec = F.subcommands(spec)[sub]
        self.sub_help.configure(text=sspec.get('help') or (sspec.get('description') or '').split('\n')[0])
        hint = self._hint
        ttk.Label(self._subhost, text=f'{sub} options', font=('TkDefaultFont', 9, 'bold')).pack(anchor='w', pady=(6, 2))
        self.form_sub = FormFrame(self._subhost, F.fields(sspec), self._sub_mem.get(sub), hint, self._update_preview)
        self.form_sub.pack(fill='x', anchor='w')
        self._show_reqs()
        self._update_preview()

    def _show_about(self):
        win = tk.Toplevel(self)
        win.title(self.cur.title if self.cur else 'About')
        txt = tk.Text(win, wrap='word', width=100, height=30)
        txt.insert('1.0', getattr(self, '_about', '').replace('``', ''))
        txt.configure(state='disabled')
        txt.pack(fill='both', expand=True)

    # ---- requirements ----------------------------------------------------------------------
    def _show_reqs(self):
        for c in self.req.winfo_children():
            c.destroy()
        t = self.cur
        if t is None:
            return
        res = D.check(t.deps_for(self.sub_var.get() or None), self.settings)
        if not res:
            ttk.Label(self.req, text='Needs nothing beyond FFOracle itself.', foreground=OK_FG).pack(anchor='w')
            return
        for d, ok, detail in res:
            line = f'{"✓" if ok else "✗"} {d.title} — {d.why}'
            if not ok:
                line += f'  ({detail})'
                if d.fix:
                    line += f'\n     {d.fix}'
            ttk.Label(self.req, text=line, foreground=OK_FG if ok else BAD_FG, justify='left',
                      wraplength=760).pack(anchor='w')
        pk = D.missing_packages(res)
        if pk:
            ttk.Button(self.req, text='Install ' + ', '.join(pk) + '…',
                       command=lambda pk=pk: self._install(pk)).pack(anchor='w', pady=2)

    def _install(self, packages):
        cmd = D.pip_command(packages)
        if not messagebox.askyesno(
                'Install Python packages',
                'Install ' + ', '.join(packages) + ' into the Python that runs FFOracle?\n\n'
                + C.command_text(cmd) + '\n\nThis downloads them from PyPI.'):
            return
        self.driver.start(cmd, display=C.command_text(cmd), on_done=self._installed, capture=True)

    def _installed(self, rc):
        D.refresh()
        self._show_reqs()
        self._fill_tree()
        if rc != 0:
            messagebox.showwarning('Install failed', D.install_advice('\n'.join(self.driver.captured())))

    def _on_settings(self):
        D.refresh()
        self._show_reqs()
        self._fill_tree()
        self.paths.refresh()

    # ---- command ---------------------------------------------------------------------------
    def _argv(self):
        spec = self._cur_spec()
        if spec is None or 'error' in spec:
            return None, ['no tool']
        top = self.form_top.values() if self.form_top else {}
        sub = self.sub_var.get() or None
        subv = self.form_sub.values() if (sub and self.form_sub) else {}
        return F.build_argv(spec, top, sub, subv)

    def _update_preview(self):
        if self.cur is None:
            return
        argv, errors = self._argv()
        if argv is None:
            return
        self.cmd_var.set(C.command_text(self.cur.command(argv)))
        self.err_lbl.configure(text='; '.join(errors))

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.cmd_var.get())

    def _run(self):
        t = self.cur
        if t is None:
            return
        argv, errors = self._argv()
        if errors:
            messagebox.showerror('Check the options', '\n'.join(errors))
            return
        sub = self.sub_var.get() or None
        missing = [d.title for d, ok, _ in D.check(t.deps_for(sub), self.settings) if not ok]
        if missing and not messagebox.askyesno(
                'Missing requirements', 'Not found: ' + ', '.join(missing) + '.\n\nRun anyway?'):
            return
        top = self.form_top.values() if self.form_top else {}
        mem = self.settings.remembered(t.key)
        subs = dict(mem.get('subs') or {})
        if sub and self.form_sub:
            subs[sub] = self.form_sub.values()
        self.settings.remember(t.key, {'top': top, 'sub': sub, 'subs': subs})
        self.settings.save()
        cmd = t.command(argv)
        spec = self._cur_spec()
        self._outputs = F.output_paths(spec, top, sub, subs.get(sub) if sub else None)
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd), on_done=self._done)

    def _done(self, rc):
        self.open_btn.configure(state='normal' if getattr(self, '_outputs', None) else 'disabled')

    def _stop(self):
        self.driver.stop()

    def _on_running(self, running: bool):
        self.run_btn.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')

    def _open_output(self):
        import os
        for p in getattr(self, '_outputs', None) or []:
            q = p if os.path.isdir(p) else os.path.dirname(os.path.abspath(p))
            if os.path.isdir(q):
                open_in_default_app(q)
                return
        messagebox.showinfo('No output yet', 'The output path does not exist yet.')

    def _reset(self):
        t = self.cur
        if t is None:
            return
        self.settings.last.pop(t.key, None)
        self.cur = None
        self.show_tool(t)
