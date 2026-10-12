"""Widgets shared by the tool views: a scrollable frame, a path entry with a browse button,
the form built from a tool's fields, the streaming log, and a background-job helper."""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..gui_stub import tk, ttk, filedialog, messagebox, ScrolledText
from . import forms as F
from .runner import ToolProcess

MONO = ('Consolas', 9)
HINT_FG = '#666'
OK_FG = '#070'
BAD_FG = '#a00'


class ScrollFrame(ttk.Frame):
    """A vertically scrolling container: put children in ``.inner``."""

    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.vsb = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.vsb.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        for w in (self.canvas, self.inner):
            w.bind('<Enter>', lambda e: self._wheel(True))
            w.bind('<Leave>', lambda e: self._wheel(False))

    def _wheel(self, on: bool):
        if on:
            self.canvas.bind_all('<MouseWheel>', self._on_wheel)
            self.canvas.bind_all('<Button-4>', self._on_wheel)
            self.canvas.bind_all('<Button-5>', self._on_wheel)
        else:
            for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                self.canvas.unbind_all(seq)

    def _on_wheel(self, e):
        if self.inner.winfo_height() <= self.canvas.winfo_height():
            return
        step = -1 if (getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0) else 1
        self.canvas.yview_scroll(step * 2, 'units')

    def reset(self):
        for c in self.inner.winfo_children():
            c.destroy()
        self.canvas.yview_moveto(0)


def browse(kind: str, var, title: str = '', filetypes=None):
    """Ask for a file / folder / save path and store it in ``var``."""
    cur = var.get().strip()
    start = cur if os.path.isdir(cur) else (os.path.dirname(cur) if cur else '')
    opts = {'title': title or 'Choose'}
    if start and os.path.isdir(start):
        opts['initialdir'] = start
    if kind == 'dir':
        p = filedialog.askdirectory(**opts)
    elif kind == 'save':
        if cur:
            opts['initialfile'] = os.path.basename(cur)
        p = filedialog.asksaveasfilename(filetypes=filetypes or [('All files', '*.*')], **opts)
    else:
        p = filedialog.askopenfilename(filetypes=filetypes or [('All files', '*.*')], **opts)
    if p:
        var.set(os.path.normpath(p))
    return p


class PathEntry(ttk.Frame):
    """Entry + "…" button for a file, folder or save path."""

    def __init__(self, parent, kind: str = 'file', value: str = '', width: int = 50, title: str = '',
                 filetypes=None, textvariable=None):
        super().__init__(parent)
        self.var = textvariable or tk.StringVar(value=value)
        self.entry = ttk.Entry(self, textvariable=self.var, width=width)
        self.entry.pack(side='left', fill='x', expand=True)
        ttk.Button(self, text='…', width=3,
                   command=lambda: browse(kind, self.var, title, filetypes)).pack(side='left', padx=(2, 0))

    def get(self) -> str:
        return self.var.get().strip()

    def set(self, v: str):
        self.var.set(v or '')


class FormFrame(ttk.Frame):
    """Inputs for a list of ``forms.Field``: one row per field, its help underneath.
    ``values()`` returns {dest: value}; an untouched text field is '' (the tool's default)."""

    def __init__(self, parent, flds: Sequence[F.Field], initial: Optional[Dict[str, Any]] = None,
                 hint: Optional[Callable[[F.Field], str]] = None, on_change: Optional[Callable] = None):
        super().__init__(parent)
        self.flds = list(flds)
        self.vars: Dict[str, Any] = {}
        self._on_change = on_change
        initial = initial or {}
        self.columnconfigure(1, weight=1)
        r = 0
        for f in self.flds:
            r = self._row(r, f, initial, hint)
        if not self.flds:
            ttk.Label(self, text='(no options)', foreground=HINT_FG).grid(row=0, column=0, sticky='w')

    def _changed(self, *_):
        if self._on_change:
            self._on_change()

    def _row(self, r, f: F.Field, initial, hint):
        label = f.label + (' *' if f.required else '')
        start = initial.get(f.dest)
        if f.kind == 'flag':
            v = tk.BooleanVar(value=bool(start))
            ttk.Checkbutton(self, text=f.option or f.dest, variable=v).grid(row=r, column=0, columnspan=2, sticky='w')
        elif f.kind == 'count':
            v = tk.StringVar(value=str(start or 0))
            ttk.Label(self, text=label).grid(row=r, column=0, sticky='w', padx=(0, 6))
            ttk.Spinbox(self, from_=0, to=9, width=4, textvariable=v).grid(row=r, column=1, sticky='w')
        elif f.kind == 'choice':
            v = tk.StringVar(value='' if start is None else str(start))
            ttk.Label(self, text=label).grid(row=r, column=0, sticky='w', padx=(0, 6))
            vals = ([] if f.required else ['']) + [str(c) for c in f.choices or []]
            ttk.Combobox(self, textvariable=v, values=vals, state='readonly',
                         width=max(12, min(40, max((len(x) for x in vals), default=8) + 2))
                         ).grid(row=r, column=1, sticky='w')
        else:
            if start is None and hint is not None:
                start = hint(f) or None
            v = tk.StringVar(value='' if start is None else str(start))
            ttk.Label(self, text=label).grid(row=r, column=0, sticky='w', padx=(0, 6))
            if f.path:
                PathEntry(self, f.path, textvariable=v, title=f.label).grid(row=r, column=1, sticky='ew')
            else:
                ttk.Entry(self, textvariable=v, width=24 if f.kind in ('int', 'float') else 50
                          ).grid(row=r, column=1, sticky='w' if f.kind in ('int', 'float') else 'ew')
        v.trace_add('write', self._changed)
        self.vars[f.dest] = v
        r += 1
        bits = []
        if f.help:
            bits.append(f.help)
        dt = f.default_text()
        if dt and f.kind not in ('flag',):
            bits.append(f'default: {dt}')
        if f.kind == 'list':
            bits.append('several values: separate with spaces')
        if bits:
            ttk.Label(self, text='  ·  '.join(bits), foreground=HINT_FG, wraplength=640,
                      justify='left').grid(row=r, column=0, columnspan=2, sticky='w', pady=(0, 4))
            r += 1
        return r

    def values(self) -> Dict[str, Any]:
        out = {}
        for f in self.flds:
            v = self.vars[f.dest].get()
            out[f.dest] = v
        return out

    def set_values(self, values: Dict[str, Any]):
        for k, v in values.items():
            var = self.vars.get(k)
            if var is not None:
                var.set(v)


class LogPane(ttk.Frame):
    """Monospace log with a status line and Clear / Save."""

    MAX_LINES = 20000

    def __init__(self, parent, height: int = 14):
        super().__init__(parent)
        bar = ttk.Frame(self)
        bar.pack(fill='x')
        self.status = ttk.Label(bar, text='')
        self.status.pack(side='left')
        ttk.Button(bar, text='Save log…', command=self.save).pack(side='right')
        ttk.Button(bar, text='Clear', command=self.clear).pack(side='right', padx=4)
        self.text = ScrolledText(self, height=height, wrap='none', font=MONO)
        self.text.pack(fill='both', expand=True)
        self.text.tag_configure('cmd', foreground='#225')
        self.text.tag_configure('ok', foreground=OK_FG)
        self.text.tag_configure('bad', foreground=BAD_FG)
        self.text.configure(state='disabled')
        self._n = 0

    def write(self, lines, tag: Optional[str] = None):
        if isinstance(lines, str):
            lines = [lines]
        if not lines:
            return
        at_end = self.text.yview()[1] >= 0.999
        self.text.configure(state='normal')
        for ln in lines:
            self.text.insert('end', ln + '\n', tag or ())
        self._n += len(lines)
        if self._n > self.MAX_LINES:
            cut = self._n - self.MAX_LINES
            self.text.delete('1.0', f'{cut + 1}.0')
            self._n = self.MAX_LINES
        self.text.configure(state='disabled')
        if at_end:
            self.text.see('end')

    def clear(self):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        self.text.configure(state='disabled')
        self._n = 0

    def get(self) -> str:
        return self.text.get('1.0', 'end-1c')

    def set_status(self, text: str, ok: Optional[bool] = None):
        self.status.configure(text=text, foreground=(OK_FG if ok else BAD_FG) if ok is not None else '')

    def save(self):
        p = filedialog.asksaveasfilename(title='Save log', defaultextension='.txt',
                                         filetypes=[('Text', '*.txt'), ('All files', '*.*')])
        if p:
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(self.get())


class ProcessDriver:
    """Runs one ``ToolProcess`` at a time into a ``LogPane`` (polled from Tk)."""

    def __init__(self, widget, log: LogPane, on_state: Optional[Callable[[bool], None]] = None):
        self.widget = widget
        self.log = log
        self.proc: Optional[ToolProcess] = None
        self.on_state = on_state
        self.on_done: Optional[Callable[[int], None]] = None
        self._lines: List[str] = []

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.running

    def start(self, cmd: Sequence[str], env=None, display: str = '', on_done=None, capture=False) -> bool:
        if self.running:
            messagebox.showinfo('Still running', 'Wait for the current run to finish, or stop it.')
            return False
        self.on_done = on_done
        self._lines = [] if capture else None
        self.log.write('$ ' + (display or ' '.join(cmd)), 'cmd')
        try:
            self.proc = ToolProcess(cmd, env=env).start()
        except OSError as exc:
            self.log.write(f'could not start: {exc}', 'bad')
            self.log.set_status('could not start', False)
            return False
        self.log.set_status('running…')
        if self.on_state:
            self.on_state(True)
        self.widget.after(60, self._poll)
        return True

    def captured(self) -> List[str]:
        return list(self._lines or [])

    def _poll(self):
        p = self.proc
        if p is None:
            return
        lines = p.lines()
        if lines:
            self.log.write(lines)
            if self._lines is not None:
                self._lines.extend(lines)
        rc = p.returncode
        if rc is None:
            self.log.set_status(f'running… {p.elapsed:.1f} s')
            self.widget.after(80 if lines else 150, self._poll)
            return
        more = p.lines()
        if more:
            self.log.write(more)
            if self._lines is not None:
                self._lines.extend(more)
        if p.stopped:
            self.log.write(f'[stopped after {p.elapsed:.1f} s]', 'bad')
            self.log.set_status('stopped', False)
        else:
            self.log.write(f'[exit {rc} after {p.elapsed:.1f} s]', 'ok' if rc == 0 else 'bad')
            self.log.set_status(f'exit {rc} · {p.elapsed:.1f} s', rc == 0)
        if self.on_state:
            self.on_state(False)
        cb, self.on_done = self.on_done, None
        if cb:
            cb(rc)

    def stop(self):
        if self.proc is not None:
            self.proc.stop()


def in_background(widget, work: Callable[[], Any], done: Callable[[Any, Optional[BaseException]], None]):
    """Run ``work`` on a thread; call ``done(result, error)`` back on the Tk thread."""
    box: Dict[str, Any] = {}

    def run():
        try:
            box['r'] = work()
        except BaseException as exc:                       # noqa: BLE001 - handed to done()
            box['e'] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()

    def poll():
        if t.is_alive():
            widget.after(60, poll)
        else:
            done(box.get('r'), box.get('e'))
    widget.after(30, poll)


def tree_with_scroll(parent, columns, headings, widths, height=12, show='headings'):
    """A Treeview with a vertical scrollbar, packed into its own frame (returned first)."""
    fr = ttk.Frame(parent)
    tv = ttk.Treeview(fr, columns=columns, show=show, height=height)
    for c, h, w in zip(columns, headings, widths):
        tv.heading(c, text=h)
        tv.column(c, width=w, anchor='w', stretch=(w >= 200))
    sb = ttk.Scrollbar(fr, orient='vertical', command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side='left', fill='both', expand=True)
    sb.pack(side='left', fill='y')
    return fr, tv


def stamp() -> str:
    return time.strftime('%H:%M:%S')
