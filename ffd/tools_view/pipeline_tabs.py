"""Tools > FFSmith Bake and Tools > OBB Pack / Extract: the two packaging commands of
``ffd_toolkit.py`` and the OBB extractor, with what a run produced read back afterwards."""
from __future__ import annotations

import os

from ..gui_stub import tk, ttk, messagebox
from ..gui_core.base import TabBase
from ..gui_core.helpers import open_in_default_app
from . import catalog as C
from . import forms as F
from .checks import manifest_summary, read_manifest, verify_pack
from .settings import shared
from .widgets import (BAD_FG, HINT_FG, OK_FG, LogPane, PathEntry, ProcessDriver, in_background,
                      tree_with_scroll)


def _data_of(app):
    return getattr(app, 'data', app)


def _open_runner(app, key, values):
    from .tab import ToolRunnerTab
    if hasattr(app, 'open_view'):
        tr = app.open_view(ToolRunnerTab)
        if tr is not None:
            tr.select_tool(key, values)


class FFSmithBakeTab(TabBase):
    LABEL = 'FFSmith Bake'
    WANTS_APP = True
    MEM = 'view:ffsmith-bake'

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        self.settings.add_listener(self._on_settings)
        mem = self.settings.remembered(self.MEM)
        pad = {'padx': 6, 'pady': 2}
        ttk.Label(self, text='Bake an FFSmith asset bundle', font=('TkDefaultFont', 11, 'bold')).pack(anchor='w', **pad)
        ttk.Label(self, text='Maps, tilesheets, sprites, text, UI and battle data from your own Android '
                             'files, in the layout FFSmith reads. The bundle is converted game data: '
                             'keep it out of git.', foreground=HINT_FG, wraplength=900,
                  justify='left').pack(anchor='w', **pad)
        box = ttk.LabelFrame(self, text='Source', padding=6)
        box.pack(fill='x', **pad)
        box.columnconfigure(1, weight=1)
        self.src = tk.StringVar(value=mem.get('src', 'proper'))
        ttk.Radiobutton(box, text='Proper OBB folder', variable=self.src, value='proper').grid(row=0, column=0, sticky='w')
        self.proper = PathEntry(box, 'dir', mem.get('proper') or self.settings.path('proper_obb'))
        self.proper.grid(row=0, column=1, sticky='ew')
        ttk.Radiobutton(box, text='main.obb', variable=self.src, value='obb').grid(row=1, column=0, sticky='w')
        self.obb = PathEntry(box, 'file', mem.get('obb') or self.settings.path('main_obb'),
                             filetypes=[('OBB', '*.obb'), ('All files', '*.*')])
        self.obb.grid(row=1, column=1, sticky='ew')
        out = ttk.LabelFrame(self, text='Bundle', padding=6)
        out.pack(fill='x', **pad)
        out.columnconfigure(1, weight=1)
        ttk.Label(out, text='Output folder').grid(row=0, column=0, sticky='w')
        self.out = PathEntry(out, 'dir', mem.get('out', ''))
        self.out.grid(row=0, column=1, sticky='ew')
        opt = ttk.Frame(out)
        opt.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Label(opt, text='Only the first N maps').pack(side='left')
        self.limit = tk.StringVar(value=mem.get('limit', ''))
        ttk.Entry(opt, textvariable=self.limit, width=6).pack(side='left', padx=(4, 12))
        ttk.Label(opt, text='Only map').pack(side='left')
        self.only = tk.StringVar(value=mem.get('only', ''))
        ttk.Entry(opt, textvariable=self.only, width=14).pack(side='left', padx=4)
        ttk.Label(opt, text='(both empty = everything)', foreground=HINT_FG).pack(side='left')
        btns = ttk.Frame(self)
        btns.pack(fill='x', **pad)
        self.run_btn = ttk.Button(btns, text='Bake', command=self._run)
        self.run_btn.pack(side='left')
        self.stop_btn = ttk.Button(btns, text='Stop', command=lambda: self.driver.stop(), state='disabled')
        self.stop_btn.pack(side='left', padx=4)
        ttk.Button(btns, text='Open bundle folder', command=self._open).pack(side='left')
        ttk.Button(btns, text='Read manifest', command=self._show_manifest).pack(side='left', padx=4)
        ttk.Button(btns, text='Show in Tool Runner',
                   command=lambda: _open_runner(self.app, 'toolkit:bake-ffsmith', self._values())).pack(side='right')
        pw = ttk.Panedwindow(self, orient='vertical')
        pw.pack(fill='both', expand=True, **pad)
        mf = ttk.LabelFrame(pw, text='Manifest', padding=2)
        fr, self.man = tree_with_scroll(mf, ('key', 'value'), ('Entry', 'Value'), (160, 700), height=8)
        fr.pack(fill='both', expand=True)
        pw.add(mf, weight=1)
        self.log = LogPane(pw, height=10)
        pw.add(self.log, weight=2)
        self.driver = ProcessDriver(self, self.log, self._on_running)

    def _on_settings(self):
        if not self.proper.get():
            self.proper.set(self.settings.path('proper_obb'))
        if not self.obb.get():
            self.obb.set(self.settings.path('main_obb'))

    def _values(self):
        v = {'out_dir': self.out.get(), 'limit': self.limit.get().strip(), 'only': self.only.get().strip(),
             'proper': '', 'obb': ''}
        v['proper' if self.src.get() == 'proper' else 'obb'] = (self.proper if self.src.get() == 'proper' else self.obb).get()
        return v

    def _run(self):
        v = self._values()
        argv, errors = F.build_argv(C.BAKE_SPEC, v)
        src = v['proper'] or v['obb']
        if not src:
            errors.append('choose the proper OBB folder or main.obb')
        elif not os.path.exists(src):
            errors.append(f'not found: {src}')
        if errors:
            messagebox.showerror('Check the options', '\n'.join(errors))
            return
        self.settings.remember(self.MEM, {'src': self.src.get(), 'proper': self.proper.get(), 'obb': self.obb.get(),
                                          'out': self.out.get(), 'limit': v['limit'], 'only': v['only']})
        self.settings.save()
        tool = C.by_key(C.TOOLS)['toolkit:bake-ffsmith']
        cmd = tool.command(argv)
        self.man.delete(*self.man.get_children())
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd), on_done=self._done)

    def _done(self, rc):
        if rc == 0:
            self._show_manifest()

    def _show_manifest(self):
        self.man.delete(*self.man.get_children())
        out = self.out.get()
        try:
            m = read_manifest(out) if out else None
        except (OSError, ValueError) as exc:
            self.man.insert('', 'end', values=('manifest.json', f'unreadable: {exc}'))
            return
        if m is None:
            self.man.insert('', 'end', values=('manifest.json', 'not found in the output folder'))
            return
        for k, text in manifest_summary(m):
            self.man.insert('', 'end', values=(k, text))

    def _open(self):
        out = self.out.get()
        if out and os.path.isdir(out):
            open_in_default_app(out)
        else:
            messagebox.showinfo('No bundle yet', 'Choose an output folder and bake first.')

    def _on_running(self, running):
        self.run_btn.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')


class ObbToolsTab(TabBase):
    LABEL = 'OBB Pack / Extract'
    WANTS_APP = True
    MEM = 'view:obb'

    def __init__(self, parent, app):
        super().__init__(parent, _data_of(app))
        self.app = app
        self.settings = shared()
        mem = self.settings.remembered(self.MEM)
        pad = {'padx': 6, 'pady': 3}
        ttk.Label(self, text='main.obb: extract and pack', font=('TkDefaultFont', 11, 'bold')).pack(anchor='w', **pad)
        ex = ttk.LabelFrame(self, text='Extract', padding=6)
        ex.pack(fill='x', **pad)
        ex.columnconfigure(1, weight=1)
        ttk.Label(ex, text='main.obb').grid(row=0, column=0, sticky='w')
        self.x_obb = PathEntry(ex, 'file', mem.get('x_obb') or self.settings.path('main_obb'),
                               filetypes=[('OBB', '*.obb'), ('All files', '*.*')])
        self.x_obb.grid(row=0, column=1, sticky='ew')
        ttk.Label(ex, text='Output folder').grid(row=1, column=0, sticky='w')
        self.x_out = PathEntry(ex, 'dir', mem.get('x_out', ''))
        self.x_out.grid(row=1, column=1, sticky='ew')
        mrow = ttk.Frame(ex)
        mrow.grid(row=2, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.mode = tk.StringVar(value=mem.get('mode', 'proper'))
        ttk.Radiobutton(mrow, text='proper — decode to .png / .ogg / .msd (what the views and the bake read)',
                        variable=self.mode, value='proper').pack(anchor='w')
        ttk.Radiobutton(mrow, text='raw — payloads verbatim (.dat); repackable with Pack',
                        variable=self.mode, value='raw').pack(anchor='w')
        xb = ttk.Frame(ex)
        xb.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.x_btn = ttk.Button(xb, text='Extract', command=self._extract)
        self.x_btn.pack(side='left')
        self.use_btn = ttk.Button(xb, text='Use as the proper OBB folder', command=self._use_as_proper,
                                  state='disabled')
        self.use_btn.pack(side='left', padx=4)

        pk = ttk.LabelFrame(self, text='Pack', padding=6)
        pk.pack(fill='x', **pad)
        pk.columnconfigure(1, weight=1)
        ttk.Label(pk, text='Folder of entries').grid(row=0, column=0, sticky='w')
        self.p_in = PathEntry(pk, 'dir', mem.get('p_in', ''))
        self.p_in.grid(row=0, column=1, sticky='ew')
        ttk.Label(pk, text='New .obb').grid(row=1, column=0, sticky='w')
        self.p_out = PathEntry(pk, 'save', mem.get('p_out', ''), filetypes=[('OBB', '*.obb'), ('All files', '*.*')])
        self.p_out.grid(row=1, column=1, sticky='ew')
        pb = ttk.Frame(pk)
        pb.grid(row=2, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.p_btn = ttk.Button(pb, text='Pack', command=self._pack)
        self.p_btn.pack(side='left')
        self.v_btn = ttk.Button(pb, text='Read back and compare', command=self._verify)
        self.v_btn.pack(side='left', padx=4)
        self.verdict = ttk.Label(pk, text='', wraplength=900, justify='left')
        self.verdict.grid(row=3, column=0, columnspan=2, sticky='w')
        bar = ttk.Frame(self)
        bar.pack(fill='x', **pad)
        self.stop_btn = ttk.Button(bar, text='Stop', command=lambda: self.driver.stop(), state='disabled')
        self.stop_btn.pack(side='left')
        ttk.Button(bar, text='Show extract in Tool Runner', command=lambda: _open_runner(
            self.app, 'ffd_obb_extractor.py', self._x_values())).pack(side='right')
        ttk.Button(bar, text='Show pack in Tool Runner', command=lambda: _open_runner(
            self.app, 'toolkit:pack-obb', {'in_folder': self.p_in.get(), 'out_obb': self.p_out.get()})).pack(side='right', padx=4)
        self.log = LogPane(self, height=12)
        self.log.pack(fill='both', expand=True, **pad)
        self.driver = ProcessDriver(self, self.log, self._on_running)

    def _remember(self):
        self.settings.remember(self.MEM, {'x_obb': self.x_obb.get(), 'x_out': self.x_out.get(),
                                          'mode': self.mode.get(), 'p_in': self.p_in.get(),
                                          'p_out': self.p_out.get()})
        self.settings.save()

    def _x_values(self):
        return {'obb_path': self.x_obb.get(), 'mode': self.mode.get(), 'out': self.x_out.get()}

    def _extract(self):
        obb, out = self.x_obb.get(), self.x_out.get()
        if not os.path.isfile(obb):
            messagebox.showerror('Extract', 'Choose your main.obb.')
            return
        if not out:
            messagebox.showerror('Extract', 'Choose an output folder.')
            return
        self._remember()
        tool = C.by_key(C.TOOLS)['ffd_obb_extractor.py']
        cmd = tool.command([obb, '--mode', self.mode.get(), '--out', out])
        self.use_btn.configure(state='disabled')
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd), on_done=self._extracted)

    def _extracted(self, rc):
        if rc == 0 and self.mode.get() == 'proper':
            self.use_btn.configure(state='normal')

    def _use_as_proper(self):
        paths = dict(self.settings.paths)
        paths['proper_obb'] = self.x_out.get()
        self.settings.set_paths(paths)
        messagebox.showinfo('Proper OBB folder', 'The analyzers, the bake and the tools now read '
                                                 + self.x_out.get())

    def _pack(self):
        src, out = self.p_in.get(), self.p_out.get()
        if not os.path.isdir(src):
            messagebox.showerror('Pack', 'Choose the folder to pack.')
            return
        if not out:
            messagebox.showerror('Pack', 'Choose where to write the .obb.')
            return
        if os.path.exists(out) and not messagebox.askyesno('Pack', f'{out} exists. Replace it?'):
            return
        self._remember()
        tool = C.by_key(C.TOOLS)['toolkit:pack-obb']
        cmd = tool.command([src, out])
        self.verdict.configure(text='')
        self.driver.start(cmd, env=self.settings.env(), display=C.command_text(cmd),
                          on_done=lambda rc: rc == 0 and self._verify())

    def _verify(self):
        src, out = self.p_in.get(), self.p_out.get()
        if not (os.path.isdir(src) and os.path.isfile(out)):
            self.verdict.configure(text='Needs the folder and the .obb.', foreground=BAD_FG)
            return
        self.verdict.configure(text='Reading the .obb back…', foreground=HINT_FG)
        in_background(self, lambda: verify_pack(src, out), self._verified)

    def _verified(self, res, err):
        if err is not None:
            self.verdict.configure(text=f'Read-back failed: {type(err).__name__}: {err}', foreground=BAD_FG)
            return
        n, problems = res
        if problems:
            self.verdict.configure(text=f'{n} entries read back; differences:\n' + '\n'.join(problems),
                                   foreground=BAD_FG)
        else:
            self.verdict.configure(text=f'{n} entries read back: every file matches the folder byte for byte.',
                                   foreground=OK_FG)

    def _on_running(self, running):
        for b in (self.x_btn, self.p_btn, self.v_btn):
            b.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')
