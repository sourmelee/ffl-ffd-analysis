"""Retail-encounter page of the Battle Sandbox (``ffd.services.encounter``)."""
from __future__ import annotations

from ..gui_stub import tk, ttk
from ..battle import actor as A
from ..services.assets import AssetSource, default_raw_dir
from ..services.tables import DataContext
from ..services import encounter as E

MONO = ('Consolas', 9)


class EncounterPanel(ttk.Frame):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.data = data
        self.gd = None
        self.enc = None
        self.ctx = None
        self._build()
        self.reload()

    # ------------------------------------------------------------------ UI
    def _build(self):
        pw = ttk.Panedwindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True)
        left = ttk.Frame(pw)
        self.flt = tk.StringVar()
        fe = ttk.Entry(left, textvariable=self.flt)
        fe.pack(fill='x')
        fe.bind('<KeyRelease>', lambda _e: self._fill_forms())
        box = ttk.Frame(left)
        box.pack(fill='both', expand=True)
        self.forms = ttk.Treeview(box, show='tree', selectmode='browse', height=14)
        ys = ttk.Scrollbar(box, orient='vertical', command=self.forms.yview)
        self.forms.configure(yscrollcommand=ys.set)
        self.forms.pack(side='left', fill='both', expand=True)
        ys.pack(side='left', fill='y')
        pf = ttk.LabelFrame(left, text='party (job, level, hand item ids)')
        pf.pack(fill='x', pady=4)
        self.party_vars = []
        for i in range(4):
            row = ttk.Frame(pf)
            row.pack(fill='x')
            jv, lv, hv = tk.StringVar(value='1'), tk.IntVar(value=10), tk.StringVar(value='1')
            ttk.Label(row, text=f'{i}').pack(side='left')
            self._job_cb = ttk.Combobox(row, textvariable=jv, width=16)
            self._job_cb.pack(side='left')
            ttk.Spinbox(row, from_=1, to=99, textvariable=lv, width=4).pack(side='left', padx=2)
            ttk.Entry(row, textvariable=hv, width=8).pack(side='left')
            self.party_vars.append((jv, lv, hv, self._job_cb))
        opt = ttk.Frame(left)
        opt.pack(fill='x')
        self.ai = tk.StringVar(value='script')
        ttk.Label(opt, text='monster AI').pack(side='left')
        ttk.Combobox(opt, textvariable=self.ai, values=('attack', 'script'), width=7, state='readonly').pack(side='left')
        self.pl = tk.StringVar(value='attack')
        ttk.Label(opt, text='party').pack(side='left', padx=(6, 0))
        ttk.Combobox(opt, textvariable=self.pl, values=('attack', 'manual', 'auto'), width=7, state='readonly').pack(side='left')
        ttk.Label(opt, text='seed').pack(side='left', padx=(6, 0))
        self.seed = tk.IntVar(value=1)
        ttk.Entry(opt, textvariable=self.seed, width=5).pack(side='left')
        ttk.Button(left, text='Build encounter', command=self._build_enc).pack(fill='x', pady=4)
        self.note = ttk.Label(left, text='', foreground='#a40', wraplength=300, justify='left')
        self.note.pack(anchor='w')
        pw.add(left, weight=1)

        mid = ttk.Frame(pw)
        ctl = ttk.Frame(mid)
        ctl.pack(fill='x')
        ttk.Button(ctl, text='Frame ▶', command=lambda: self._step(1)).pack(side='left')
        ttk.Button(ctl, text='×30', command=lambda: self._step(30)).pack(side='left', padx=2)
        ttk.Button(ctl, text='Run ▶▶', command=self._run).pack(side='left')
        self.st_lbl = ttk.Label(ctl, text='', foreground='#555')
        self.st_lbl.pack(side='left', padx=8)
        mf = ttk.Frame(mid)
        mf.pack(fill='x', pady=2)
        ttk.Label(mf, text='command').pack(side='left')
        self.cmd = tk.StringVar()
        self.cmd_cb = ttk.Combobox(mf, textvariable=self.cmd, width=18, state='readonly')
        self.cmd_cb.pack(side='left')
        ttk.Label(mf, text='target').pack(side='left', padx=(6, 0))
        self.tgt = tk.StringVar()
        self.tgt_cb = ttk.Combobox(mf, textvariable=self.tgt, width=18, state='readonly')
        self.tgt_cb.pack(side='left')
        ttk.Button(mf, text='Issue', command=self._issue).pack(side='left', padx=4)
        cols = ('side', 'name', 'lv', 'hp', 'mp', 'atb', 'status')
        self.tbl = ttk.Treeview(mid, columns=cols, show='tree headings', selectmode='browse', height=13)
        self.tbl.heading('#0', text='slot')
        self.tbl.column('#0', width=44, stretch=False)
        for c, w in zip(cols, (40, 150, 36, 90, 50, 90, 220)):
            self.tbl.heading(c, text=c)
            self.tbl.column(c, width=w, stretch=c in ('name', 'status'))
        self.tbl.tag_configure('ko', foreground='#999')
        self.tbl.tag_configure('wait', background='#ffd966')
        self.tbl.pack(fill='x')
        self.tbl.bind('<<TreeviewSelect>>', lambda _e: self._inspect())
        self.log = tk.Text(mid, font=MONO, height=16, wrap='none')
        self.log.pack(fill='both', expand=True)
        pw.add(mid, weight=3)

        right = ttk.Frame(pw)
        self.ftree = ttk.Treeview(right, columns=('off', 'value'), show='tree headings', selectmode='browse')
        self.ftree.heading('#0', text='BTLACT field')
        self.ftree.column('#0', width=150)
        self.ftree.heading('off', text='off')
        self.ftree.column('off', width=60, stretch=False)
        self.ftree.heading('value', text='value')
        self.ftree.column('value', width=160)
        self.ftree.pack(fill='both', expand=True)
        pw.add(right, weight=2)

    # --------------------------------------------------------------- data
    def reload(self):
        src = AssetSource(self.data, default_raw_dir())
        self.ctx = DataContext(src)
        try:
            self.gd = E.GameData(src)
        except Exception as e:
            self.gd = None
            self.note.config(text=f'{e}')
            return
        names = [f'{j.id} {self._nm("jobs", j.id)}' for j in self.gd.jobs]
        for jv, _lv, _hv, cb in self.party_vars:
            cb.configure(values=names)
            jv.set(names[1] if len(names) > 1 else '1')
        cov = E.ai_coverage(self.gd)
        self.note.config(text=f"monster AI 'script': {len(cov['ok'])} of {len(cov['ok']) + len(cov['blocked'])} "
                              "retail scripts run on the ARM-verified BSC executor. 'attack' = sandbox stand-in "
                              '(plain auto attack).')
        self._fill_forms()

    def _nm(self, table, i):
        try:
            r = self.ctx.row(table, i) if self.ctx and self.ctx.available() else None
        except Exception:
            r = None
        return r.name if r else ''

    def _fill_forms(self):
        if self.gd is None:
            return
        q = self.flt.get().strip().lower()
        self.forms.delete(*self.forms.get_children())
        groups = {}
        for b, f, rec in self.gd.formation_list():
            mons = ', '.join(self._nm('monsters', e['enemy_id']) or str(e['enemy_id']) for e in rec['enemies'])
            label = f'{f}: {mons}'
            if q and q not in label.lower() and q != f'{b}/{f}':
                continue
            if b not in groups:
                groups[b] = self.forms.insert('', 'end', iid=f'b{b}', text=f'bank {b}', open=bool(q))
            self.forms.insert(groups[b], 'end', iid=f'{b}/{f}', text=label)

    # -------------------------------------------------------------- session
    def _build_enc(self):
        sel = self.forms.selection()
        if not sel or '/' not in sel[0] or self.gd is None:
            self.note.config(text='pick a formation')
            return
        b, f = map(int, sel[0].split('/'))
        party = []
        for jv, lv, hv, _cb in self.party_vars:
            try:
                job = int(jv.get().split()[0])
                hands = tuple(int(x, 0) for x in hv.get().replace(',', ' ').split()[:2]) + (0, 0)
                party.append(E.MemberSpec(job, max(1, min(99, lv.get())), hands[:2]))
            except (ValueError, IndexError):
                continue
        self.enc = E.Encounter(self.gd, b, f, party, ai=self.ai.get(), player=self.pl.get(), seed=self.seed.get())
        self._show()

    def _step(self, n):
        if self.enc:
            self.enc.step(n)
            self._show()

    def _run(self):
        if self.enc:
            self.enc.run()
            self._show()

    def _issue(self):
        e = self.enc
        if e is None or e.waiting is None:
            return
        try:
            cmd = int(self.cmd.get().split()[0])
            tgt = int(self.tgt.get().split()[0])
        except (ValueError, IndexError):
            return
        e.choose(e.waiting, cmd, tgt)
        self._show()

    def _show(self):
        e = self.enc
        if e is None:
            return
        keep = self.tbl.selection()
        self.tbl.delete(*self.tbl.get_children())
        for r in e.summary():
            s = r['slot']
            name = self._nm('monsters', r['id']) if r['side'] else f'party {s}'
            st = [A.STATUS_BITS.get(i, f'b{i}') for i in range(16) if r['status'] >> i & 1]
            tags = ('ko',) if r['ko'] else ()
            if e.waiting == s:
                tags += ('wait',)
            self.tbl.insert('', 'end', iid=str(s), text=str(s),
                            values=(r['side'], name, r['level'], f"{r['hp']}/{r['max_hp']}", r['mp'],
                                    f"{r['atb']}/{r['atb_max']}", ' '.join(st)), tags=tags)
        if keep and self.tbl.exists(keep[0]):
            self.tbl.selection_set(keep[0])
        ph = {2: 'running', 3: 'victory', 4: 'defeat', 5: 'escaped', 6: 'script end',
              7: 'teleported'}.get(e.bt.phase, f'phase {e.bt.phase}')
        if e.returned is not None:
            ph += ' — EndBattle → ' + {3: 'field', 1: 'title (GAME OVER)'}.get(e.returned, f'mode {e.returned}')
        elif e.bt.phase >= 3:
            ph += {3: ' — item window', 4: ' — EndBattle'}.get(e.bt.main_state, ' — end phase running')
        if e.returned is not None or e.bt.phase >= 3:
            ph += f' — gil {e.gil}'
        self.st_lbl.config(text=f'frame {e.frame} — {ph}' + (f' — waiting for party {e.waiting}' if e.waiting is not None
                                                             else '') + (f' — {e.stopped}' if e.stopped else ''))
        self.log.delete('1.0', 'end')
        self.log.insert('end', '\n'.join(f'{ev.frame:6d}  {ev.text}' for ev in e.events))
        self.log.see('end')
        if e.waiting is not None:
            a = e.actors[e.waiting]
            cmds = []
            i = 0
            while i < 64:
                c = a.i32(0x2b4 + 4 * i)
                if c < 0:
                    break
                cmds.append(f'{c} {self._nm("commands", c)}')
                i += 1
            self.cmd_cb.configure(values=cmds)
            if cmds and self.cmd.get() not in cmds:
                self.cmd.set(cmds[0])
            tg = [f'{s} {self._nm("monsters", e.actors[s].member_id) if e.actors[s].side else "party"}'
                  for s in e.targets(1) + e.targets(0)]
            self.tgt_cb.configure(values=tg)
            if tg:
                self.tgt.set(tg[0])
        self._inspect()

    def _inspect(self):
        self.ftree.delete(*self.ftree.get_children())
        sel = self.tbl.selection()
        if not sel or self.enc is None:
            return
        a = self.enc.actors[int(sel[0])]
        for n, o, kd, _c, _ev in A.BTLACT_CATALOG:
            v = a.get(o, kd)
            self.ftree.insert('', 'end', text=n, values=(f'+0x{o:03x}', f'0x{v:x}' if n in ('status', 'state', 'act', 'result') else v))
