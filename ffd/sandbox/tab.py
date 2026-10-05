"""Battle Sandbox — the conformance vectors replayed on the battle models step by step:
1 000 scenarios (150 whole actions frame by frame — commands, spells, scripts, reactions,
Backup, stances, Escape, phase 5, InitBtlStatus — and 850 single-routine calls), every
actor's BTLACT fields per step with the previous value and the catalog's confidence /
evidence, changed bytes no field names (RE leads), the call trace and RNG draws of the step,
the verdict against the ORIGINAL code's recorded outputs, and a hit / damage probe."""
from __future__ import annotations

from ..gui_stub import tk, ttk
from ..gui_core.base import TabBase
from ..battle import actor as A
from ..services import battle as B

MONO = ('Consolas', 9)
BITS = {'status': A.STATUS_BITS, 'state': A.STATE_BITS, 'act': A.ACT_BITS}


def _bits(name, v):
    names = BITS.get(name)
    if not names or not isinstance(v, int):
        return str(v)
    on = [names.get(i, f'b{i}') for i in range(32) if v >> i & 1]
    return f'0x{v:x}' + (f" [{', '.join(on)}]" if on else '')


class BattleSandboxTab(TabBase):
    LABEL = "Battle Sandbox"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.lib = B.load_library()
        self.sess = None
        self.view_k = 0
        self._build()
        self._fill_lib()

    # ------------------------------------------------------------------ UI
    def _build(self):
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=4, pady=4)
        vf = ttk.Frame(nb)
        nb.add(vf, text='Conformance vectors')
        from .encounter_panel import EncounterPanel
        self.encounter = EncounterPanel(nb, self.data)
        nb.add(self.encounter, text='Retail encounter')
        from .mobile_panel import MobilePanel
        self.mobile = MobilePanel(nb)
        nb.add(self.mobile, text='Mobile ↔ Android')
        self.nb = nb
        pw = ttk.Panedwindow(vf, orient='horizontal')
        pw.pack(fill='both', expand=True)

        left = ttk.Frame(pw)
        self.flt = tk.StringVar()
        fe = ttk.Entry(left, textvariable=self.flt)
        fe.pack(fill='x')
        fe.bind('<KeyRelease>', lambda _e: self._fill_lib())
        self.only_fail = tk.BooleanVar(value=False)
        self.libtree = ttk.Treeview(left, show='tree', selectmode='browse')
        ys = ttk.Scrollbar(left, orient='vertical', command=self.libtree.yview)
        self.libtree.configure(yscrollcommand=ys.set)
        self.libtree.pack(side='left', fill='both', expand=True)
        ys.pack(side='left', fill='y')
        self.libtree.bind('<<TreeviewSelect>>', lambda _e: self._load())
        pw.add(left, weight=1)

        mid = ttk.Frame(pw)
        ctl = ttk.Frame(mid)
        ctl.pack(fill='x')
        ttk.Button(ctl, text='Reset', command=self._load).pack(side='left')
        ttk.Button(ctl, text='Step ▶', command=self._step).pack(side='left', padx=2)
        ttk.Button(ctl, text='Run ▶▶', command=self._run).pack(side='left')
        self.info = ttk.Label(ctl, text='', foreground='#555')
        self.info.pack(side='left', padx=8)
        self.verdict = ttk.Label(mid, text='', font=('TkDefaultFont', 10, 'bold'))
        self.verdict.pack(anchor='w')
        cols_row = ttk.Frame(mid)
        cols_row.pack(fill='x')
        ttk.Label(cols_row, text='columns').pack(side='left')
        self.cols_var = tk.StringVar(value=', '.join(B.DEFAULT_COLS))
        ce = ttk.Entry(cols_row, textvariable=self.cols_var)
        ce.pack(side='left', fill='x', expand=True)
        ce.bind('<Return>', lambda _e: self._show())
        body = ttk.Panedwindow(mid, orient='vertical')
        body.pack(fill='both', expand=True)
        sf = ttk.Frame(body)
        self.steps = tk.Listbox(sf, height=8, font=MONO, exportselection=False)
        self.steps.pack(fill='both', expand=True)
        self.steps.bind('<<ListboxSelect>>', lambda _e: self._pick_step())
        body.add(sf, weight=1)
        af = ttk.Frame(body)
        self.actors = ttk.Treeview(af, show='headings', selectmode='browse')
        self.actors.pack(fill='both', expand=True)
        self.actors.tag_configure('changed', background='#fff2cc')
        self.actors.bind('<<TreeviewSelect>>', lambda _e: self._fill_fields())
        body.add(af, weight=2)
        pw.add(mid, weight=3)

        right = ttk.Notebook(pw)
        ff = ttk.Frame(right)
        self.ftree = ttk.Treeview(ff, columns=('off', 'value', 'prev', 'conf'), show='tree headings', selectmode='browse')
        self.ftree.heading('#0', text='BTLACT field')
        self.ftree.column('#0', width=150)
        for c, w in (('off', 64), ('value', 190), ('prev', 110), ('conf', 50)):
            self.ftree.heading(c, text=c)
            self.ftree.column(c, width=w, stretch=c == 'value')
        self.ftree.tag_configure('changed', background='#fff2cc')
        self.ftree.pack(fill='both', expand=True)
        self.ftree.bind('<<TreeviewSelect>>', lambda _e: self._evidence())
        self.only_changed = tk.BooleanVar(value=False)
        ttk.Checkbutton(ff, text='changed this step only', variable=self.only_changed,
                        command=self._fill_fields).pack(anchor='w')
        self.evid = ttk.Label(ff, text='', foreground='#555', wraplength=520, justify='left')
        self.evid.pack(anchor='w')
        right.add(ff, text='BTLACT')
        self.trace = tk.Text(right, font=MONO, wrap='none', width=60)
        right.add(self.trace, text='Trace')
        self.vtext = tk.Text(right, font=MONO, wrap='word', width=60)
        right.add(self.vtext, text='Verdict')
        pf = ttk.Frame(right)
        row = ttk.Frame(pf)
        row.pack(fill='x', pady=4)
        self.p_att, self.p_tgt, self.p_arg = tk.IntVar(value=0), tk.IntVar(value=5), tk.IntVar(value=100)
        self.p_what = tk.StringVar(value='physical')
        for lbl, var in (('attacker', self.p_att), ('target', self.p_tgt)):
            ttk.Label(row, text=lbl).pack(side='left')
            ttk.Spinbox(row, from_=0, to=12, textvariable=var, width=3).pack(side='left', padx=(0, 6))
        ttk.Combobox(row, textvariable=self.p_what, values=('physical', 'magic'), width=8,
                     state='readonly').pack(side='left')
        ttk.Label(row, text='% / magic id').pack(side='left', padx=(6, 0))
        ttk.Entry(row, textvariable=self.p_arg, width=6).pack(side='left')
        ttk.Button(row, text='probe', command=self._probe).pack(side='left', padx=6)
        self.ptext = tk.Text(pf, font=MONO, wrap='word', height=12)
        self.ptext.pack(fill='both', expand=True)
        ttk.Label(pf, text='runs IsPhysicAttackHit + CalcPhysicAttackDmg, or IsMagicHit + CalcMagicDmg, on a copy '
                           'of the current state (RNG continues from here); nothing changes',
                  foreground='#777', wraplength=520, justify='left').pack(anchor='w')
        right.add(pf, text='Probe')
        pw.add(right, weight=3)
        self._pw = pw
        self.after(80, lambda: (pw.sashpos(0, 260), pw.sashpos(1, 260 + 560)))

    def on_data_change(self):
        if hasattr(self, 'encounter'):
            self.encounter.reload()

    # ------------------------------------------------------------ library
    def _fill_lib(self):
        q = self.flt.get().strip().lower()
        self.libtree.delete(*self.libtree.get_children())
        groups = {}
        for e in self.lib:
            if q and q not in e.label.lower() and q not in e.case.lower() and q not in e.kind.lower():
                continue
            g = (e.source, e.kind)
            if g not in groups:
                parent = f'src:{e.source}'
                if not self.libtree.exists(parent):
                    self.libtree.insert('', 'end', iid=parent, open=True,
                                        text='whole actions (frame by frame)' if e.source == 'action'
                                        else 'routine calls')
                groups[g] = self.libtree.insert(parent, 'end', iid=f'g:{e.source}:{e.kind}', text=e.kind,
                                                open=bool(q))
            self.libtree.insert(groups[g], 'end', iid=str(e.idx), text=e.label)

    # ------------------------------------------------------------ session
    def _load(self):
        sel = self.libtree.selection()
        if not sel or not sel[0].isdigit():
            if self.sess is None:
                return
            entry = self.sess.entry
        else:
            entry = self.lib[int(sel[0])]
        self.sess = B.Session(entry)
        self.view_k = 0
        self._show()

    def _step(self):
        if self.sess:
            self.sess.step()
            self.view_k = len(self.sess.snapshots) - 1
            self._show()

    def _run(self):
        if self.sess:
            self.sess.run()
            self.view_k = len(self.sess.snapshots) - 1
            self._show()

    def _pick_step(self):
        sel = self.steps.curselection()
        if sel:
            self.view_k = sel[0]
            self._show(keep_steps=True)

    def _show(self, keep_steps=False):
        s = self.sess
        if s is None:
            return
        self.info.config(text=f'{s.entry.label}  |  step {s.steps_done} / {s.n_steps}')
        v = s.verdict()
        if v is None:
            self.verdict.config(text='running…', foreground='#555')
        else:
            self.verdict.config(text='MATCHES THE ORIGINAL' if v[0] else f'DIFFERS: {"; ".join(v[1][:3])}',
                                foreground='#070' if v[0] else '#b00')
        self.vtext.delete('1.0', 'end')
        if v is not None:
            self.vtext.insert('end', ('model == original (recorded outputs of libjniproxy.so)\n' if v[0] else '')
                              + '\n'.join(v[1]))
        if not keep_steps:
            self.steps.delete(0, 'end')
            for k, sn in enumerate(s.snapshots):
                moved = [sl for sl in sn.actors if s.changed_bytes(sl, k)]
                self.steps.insert('end', f'{sn.step:4d}  {sn.note}  ({len(sn.hooks)} calls, {len(sn.draws)} draws'
                                         + (f', actors changed {moved}' if moved else '') + ')')
            self.steps.selection_clear(0, 'end')
            self.steps.selection_set(self.view_k)
            self.steps.see(self.view_k)
        cols = ['slot', 'Δ bytes'] + [c.strip() for c in self.cols_var.get().split(',') if c.strip()]
        self.actors['columns'] = cols
        for c in cols:
            self.actors.heading(c, text=c)
            self.actors.column(c, width=50 if c in ('slot', 'Δ bytes') else 90, stretch=False)
        keep = self.actors.selection()
        self.actors.delete(*self.actors.get_children())
        sn = s.snapshots[self.view_k]
        for slot in sorted(sn.actors):
            a = A.Btlact(sn.actors[slot])
            nchg = len(s.changed_bytes(slot, self.view_k))
            vals = [slot, nchg or '']
            for c in cols[2:]:
                if c in A.Btlact.FIELDS:
                    o, kd = A.Btlact.FIELDS[c]
                    x = a.get(o, kd)
                    vals.append(f'0x{x:x}' if c in BITS else x)
                else:
                    vals.append('?')
            tag = ('changed',) if s.changed_bytes(slot, self.view_k) else ()
            self.actors.insert('', 'end', iid=str(slot), values=vals, tags=tag)
        moved = [i for i in self.actors.get_children() if 'changed' in self.actors.item(i, 'tags')]
        if keep and self.actors.exists(keep[0]) and (not moved or keep[0] in moved):
            self.actors.selection_set(keep[0])
        elif moved:
            self.actors.selection_set(moved[0])
        elif self.actors.get_children():
            self.actors.selection_set(self.actors.get_children()[0])
        # trace of the viewed step
        self.trace.delete('1.0', 'end')
        self.trace.insert('end', f'step {sn.step}: {sn.note}\n\ncalls (outside the resolution contract, in order):\n')
        for h in sn.hooks:
            self.trace.insert('end', '  ' + ' '.join(str(x) for x in h) + '\n')
        self.trace.insert('end', f'\nRNG draws ({len(sn.draws)}): {sn.draws}\n')
        self.trace.insert('end', f'targets {sn.targets}\nresolved {sn.cur_targets}\n')
        self._fill_fields()

    def _fill_fields(self):
        self.ftree.delete(*self.ftree.get_children())
        sel = self.actors.selection()
        if not sel or self.sess is None:
            return
        slot = int(sel[0])
        k = self.view_k
        for n, o, kd, val, prev, conf, _ev in self.sess.fields(slot, k):
            ch = val != prev
            if self.only_changed.get() and not ch:
                continue
            self.ftree.insert('', 'end', iid=n, text=n, values=(f'+0x{o:03x}', _bits(n, val),
                                                                 _bits(n, prev) if ch else '', conf),
                              tags=('changed',) if ch else ())
        un = self.sess.unnamed_changes(slot, k)
        if un:
            snap = self.sess.snapshots
            for o in un:
                self.ftree.insert('', 'end', iid=f'u{o}', text=f'(unnamed)',
                                  values=(f'+0x{o:03x}', snap[k].actors[slot][o], snap[k - 1].actors[slot][o], ''),
                                  tags=('changed',))

    def _evidence(self):
        sel = self.ftree.selection()
        if not sel:
            return
        for n, o, kd, c, e in A.BTLACT_CATALOG:
            if n == sel[0]:
                self.evid.config(text=f'{n} @+0x{o:x} ({kd}, {c}): {e}')
                return
        self.evid.config(text='a byte the catalog does not name changed in this step — RE lead')

    def _probe(self):
        self.ptext.delete('1.0', 'end')
        if self.sess is None:
            return
        r = self.sess.probe(self.p_att.get(), self.p_tgt.get(), self.p_what.get(), self.p_arg.get())
        self.ptext.insert('end', '\n'.join(f'{k}: {v}' for k, v in r.items()))
