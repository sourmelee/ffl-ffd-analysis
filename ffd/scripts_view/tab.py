"""Script Tools — two workbenches:

* **Battle scripts** (``bsc.dat``): monster AI (bank 0, id = monster id) and ability / spell
  scripts (bank 1), named disassembly, and a stepper on the reference VM (``ffd.bsc.vm``,
  ARM-differential-tested): each *Exec* is one ``BattleScriptExec`` call; executed lines are
  highlighted; flags / values / RNG / hit-by / learned are editable host state.
* **Field events**: every Android map's event pack, per-script packets with semantic links
  (items, magic, abilities, shops, effects → Effect Player, formations) and a corpus-wide
  *Find usage* index.

The **platform** switch shows a Mobile chapter scratchpad instead (``ffd.services.mobile``):
the jar-exact map / NPC command parser with the Mobile opcode table, and the Mobile
battle-script decoder (listings only — the stepper runs the Android VM)."""
from __future__ import annotations

import os
import threading

from ..gui_stub import tk, ttk
from ..gui_core.base import TabBase
from ..services.assets import AssetSource, default_raw_dir
from ..services.tables import DataContext
from ..services import scripts as S

MONO = ('Consolas', 9)


class ScriptToolsTab(TabBase):
    LABEL = "Script Tools"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.app = app if hasattr(app, 'open_view') else None
        self.raw_dir = default_raw_dir()
        self.bsc = self.ev = None
        self.step = None
        self._build_platform()
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=4, pady=4)
        b = ttk.Frame(nb)
        e = ttk.Frame(nb)
        nb.add(b, text='Battle scripts (bsc.dat)')
        nb.add(e, text='Field events')
        self.nb = nb
        self._build_bsc(b)
        self._build_ev(e)
        self.on_data_change()

    # ============================================================ platform
    def _build_platform(self):
        from ..services import mobile as M
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=4, pady=(4, 0))
        ttk.Label(bar, text='platform').pack(side='left')
        self.platform = tk.StringVar(value='Android')
        cb = ttk.Combobox(bar, textvariable=self.platform, values=('Android', 'Mobile'), width=8, state='readonly')
        cb.pack(side='left', padx=2)
        cb.bind('<<ComboboxSelected>>', lambda _e: self.on_data_change())
        self.sp_paths = {os.path.basename(p): p for p in M.scratchpads()}
        self.sp_var = tk.StringVar(value=os.path.basename(M.default_scratchpad() or ''))
        sp = ttk.Combobox(bar, textvariable=self.sp_var, values=list(self.sp_paths), width=24, state='readonly')
        sp.pack(side='left', padx=2)
        sp.bind('<<ComboboxSelected>>', lambda _e: self.platform.get() == 'Mobile' and self.on_data_change())
        ttk.Label(bar, text='Mobile = a chapter scratchpad (.sp); Android stays the authority',
                  foreground='#777').pack(side='left', padx=6)

    # ================================================================ data
    def on_data_change(self):
        if getattr(self, 'platform', None) is not None and self.platform.get() == 'Mobile':
            from ..services import mobile as M
            src = M.MobileAssets(self.sp_paths.get(self.sp_var.get()) or M.default_scratchpad())
            self.ctx = M.MobileDataContext(src)
            try:
                self.bsc = M.MobileBscService(src, self.ctx)
                self.b_note.config(text='Mobile decoder (EFFECT has 6 operand bytes); listings only')
            except Exception as e:
                self.bsc = None
                self.b_note.config(text=f'{e}')
            self.ev = M.MobileEventService(src, self.ctx)
        else:
            src = AssetSource(self.data, self.raw_dir)
            self.ctx = DataContext(src)
            try:
                self.bsc = S.BscService(src, self.ctx)
                self.b_note.config(text='')
            except Exception as e:
                self.bsc = None
                self.b_note.config(text=f'{e} — load an .obb or set $FFD_RAW_OBB')
            self.ev = S.EventService(src, self.ctx)
        self._fill_bsc_list()
        self._load_maps()

    # ======================================================== battle scripts
    def _build_bsc(self, f):
        top = ttk.Frame(f)
        top.pack(fill='x', pady=2)
        self.b_bank = tk.IntVar(value=0)
        ttk.Radiobutton(top, text='bank 0 (monster AI)', variable=self.b_bank, value=0,
                        command=self._fill_bsc_list).pack(side='left')
        ttk.Radiobutton(top, text='bank 1 (abilities / spells)', variable=self.b_bank, value=1,
                        command=self._fill_bsc_list).pack(side='left', padx=6)
        self.b_filter = tk.StringVar()
        fe = ttk.Entry(top, textvariable=self.b_filter, width=24)
        fe.pack(side='left', padx=6)
        fe.bind('<KeyRelease>', lambda _e: self._fill_bsc_list())
        self.b_hide_empty = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text='hide empty slots', variable=self.b_hide_empty,
                        command=self._fill_bsc_list).pack(side='left')
        self.b_note = ttk.Label(top, text='', foreground='#a40')
        self.b_note.pack(side='left', padx=8)

        pw = ttk.Panedwindow(f, orient='horizontal')
        pw.pack(fill='both', expand=True)
        lf = ttk.Frame(pw)
        self.b_list = ttk.Treeview(lf, columns=('label',), show='tree headings', selectmode='browse')
        self.b_list.heading('#0', text='id')
        self.b_list.heading('label', text='owner')
        self.b_list.column('#0', width=60, stretch=False)
        self.b_list.column('label', width=180)
        ys = ttk.Scrollbar(lf, orient='vertical', command=self.b_list.yview)
        self.b_list.configure(yscrollcommand=ys.set)
        self.b_list.pack(side='left', fill='both', expand=True)
        ys.pack(side='left', fill='y')
        self.b_list.bind('<<TreeviewSelect>>', lambda _e: self._load_script())
        pw.add(lf, weight=1)

        mid = ttk.Frame(pw)
        ctl = ttk.Frame(mid)
        ctl.pack(fill='x')
        ttk.Label(ctl, text='entry').pack(side='left')
        self.b_mode = tk.StringVar(value='main')
        ttk.Combobox(ctl, textvariable=self.b_mode, values=list(S.BscStepper.MODES), width=9,
                     state='readonly').pack(side='left')
        ttk.Label(ctl, text='seed').pack(side='left', padx=(6, 0))
        self.b_seed = tk.IntVar(value=1)
        ttk.Entry(ctl, textvariable=self.b_seed, width=6).pack(side='left')
        ttk.Label(ctl, text='force rand').pack(side='left', padx=(6, 0))
        self.b_force = tk.StringVar(value='')
        ttk.Entry(ctl, textvariable=self.b_force, width=5).pack(side='left')
        ttk.Button(ctl, text='Reset', command=self._reset_step).pack(side='left', padx=(8, 2))
        ttk.Button(ctl, text='Exec ▶', command=self._exec).pack(side='left')
        ttk.Button(ctl, text='Exec ×10', command=lambda: self._exec(10)).pack(side='left', padx=2)
        self.b_state = ttk.Label(ctl, text='', foreground='#555')
        self.b_state.pack(side='left', padx=6)
        self.b_lines = ttk.Treeview(mid, columns=('pc', 'bytes', 'text'), show='tree headings', selectmode='browse')
        self.b_lines.heading('#0', text='label')
        self.b_lines.column('#0', width=80, stretch=False)
        for c, w in (('pc', 60), ('bytes', 150), ('text', 420)):
            self.b_lines.heading(c, text=c)
            self.b_lines.column(c, width=w, stretch=c == 'text')
        self.b_lines.tag_configure('ran', background='#e2f0d9')
        self.b_lines.tag_configure('cur', background='#ffd966')
        ys2 = ttk.Scrollbar(mid, orient='vertical', command=self.b_lines.yview)
        self.b_lines.configure(yscrollcommand=ys2.set)
        self.b_lines.pack(side='left', fill='both', expand=True)
        ys2.pack(side='left', fill='y')
        self.b_lines.bind('<Double-1>', lambda _e: self._jump_target())
        pw.add(mid, weight=4)

        right = ttk.Notebook(pw)
        self.b_log = tk.Text(right, font=MONO, wrap='none', width=44)
        right.add(self.b_log, text='Log')
        sf = ttk.Frame(right)
        ttk.Label(sf, text='host state — one per line:\n  flag B K 0|1    value B K N    status F N\n'
                           '  hit KIND ID    learned KIND ID    actor KIND ID IDX', foreground='#555',
                  justify='left').pack(anchor='w')
        self.b_hoststate = tk.Text(sf, font=MONO, height=12, width=44)
        self.b_hoststate.pack(fill='both', expand=True)
        ttk.Button(sf, text='apply (and reset)', command=self._reset_step).pack(anchor='e')
        self.b_frames = tk.Text(sf, font=MONO, height=8, width=44)
        self.b_frames.pack(fill='x')
        right.add(sf, text='State')
        pw.add(right, weight=2)

    def _fill_bsc_list(self):
        self.b_list.delete(*self.b_list.get_children())
        if self.bsc is None:
            return
        q = self.b_filter.get().strip().lower()
        for i, label, empty in self.bsc.scripts(self.b_bank.get()):
            if empty and self.b_hide_empty.get():
                continue
            if q and q not in str(i) and q not in label.lower():
                continue
            self.b_list.insert('', 'end', iid=str(i), text=str(i), values=(label + (' (empty)' if empty else ''),))

    def _load_script(self):
        sel = self.b_list.selection()
        if not sel or self.bsc is None:
            return
        self.cur_script = (self.b_bank.get(), int(sel[0]))
        rec, lines = self.bsc.listing(*self.cur_script)
        self.b_lines.delete(*self.b_lines.get_children())
        for ln in lines:
            self.b_lines.insert('', 'end', iid=str(ln.pc), text=ln.label,
                                values=(f'{ln.pc:06x}', ln.raw[:22] + ('…' if len(ln.raw) > 22 else ''), ln.text))
        self._targets = {ln.pc: ln.target for ln in lines}
        self._reset_step()

    def _jump_target(self):
        sel = self.b_lines.selection()
        t = self._targets.get(int(sel[0])) if sel else None
        if t is not None and self.b_lines.exists(str(t)):
            self.b_lines.selection_set(str(t))
            self.b_lines.see(str(t))

    def _reset_step(self):
        if self.bsc is None or not hasattr(self, 'cur_script'):
            return
        try:
            self.step = self.bsc.stepper(*self.cur_script, mode=self.b_mode.get(), seed=self.b_seed.get())
        except NotImplementedError as e:
            self.step = None
            self.b_state.config(text=str(e))
            return
        h = self.step.host
        for line in self.b_hoststate.get('1.0', 'end').splitlines():
            p = line.split()
            try:
                if p[0] == 'flag':
                    h.flags[(int(p[1], 0), int(p[2], 0))] = bool(int(p[3], 0))
                elif p[0] == 'value':
                    h.values[(int(p[1], 0), int(p[2], 0))] = int(p[3], 0)
                elif p[0] == 'status':
                    h.status[int(p[1], 0)] = int(p[2], 0)
                elif p[0] in ('hit', 'learned'):
                    (h.hit if p[0] == 'hit' else h.learned_set).add((int(p[1], 0), int(p[2], 0)))
                elif p[0] == 'actor':
                    h.actors[(int(p[1], 0), int(p[2], 0))] = int(p[3], 0)
            except (IndexError, ValueError):
                continue
        self._show_step()

    def _exec(self, n=1):
        if self.step is None:
            return
        f = self.b_force.get().strip()
        self.step.host.forced_rand = int(f, 0) if f else None
        for _ in range(n):
            if self.step.finished:
                break
            self.step.step()
        self._show_step()

    def _show_step(self):
        st = self.step
        for iid in self.b_lines.get_children():
            self.b_lines.item(iid, tags=())
        if st is None:
            return
        for pc in st.last_trace:
            if self.b_lines.exists(str(pc)):
                self.b_lines.item(str(pc), tags=('ran',))
        if not st.ok:
            self.b_state.config(text=f'no {st.mode} entry in this script')
        else:
            pc = st.pc
            if pc and self.b_lines.exists(str(pc)):
                self.b_lines.item(str(pc), tags=('cur',))
                self.b_lines.see(str(pc))
            self.b_state.config(text=f'calls {st.calls}  pc {pc:#x}' if pc else f'calls {st.calls}  finished')
        self.b_log.delete('1.0', 'end')
        self.b_log.insert('end', '\n'.join(st.host.log))
        self.b_log.see('end')
        self.b_frames.delete('1.0', 'end')
        vm = st.vm
        for k in range(vm.top, -1, -1):
            fr = vm.frames[k]
            self.b_frames.insert('end', f'[{k}] bank {fr.bank} mode {fr.mode} pc {fr.pc:#x} prio {fr.priority} '
                                        f'att {fr.attacker} tgt {fr.target} sel {fr.selected}\n')
        if st.host.values or st.host.flags:
            self.b_frames.insert('end', 'values ' + ' '.join(f'{b}/{k}={v}' for (b, k), v in sorted(st.host.values.items()))
                                 + '\nflags ' + ' '.join(f'{b}/{k}' for (b, k), v in sorted(st.host.flags.items()) if v))

    # ============================================================ field events
    def _build_ev(self, f):
        top = ttk.Frame(f)
        top.pack(fill='x', pady=2)
        ttk.Label(top, text='find usage').pack(side='left')
        self.u_kind = tk.StringVar(value='items')
        ttk.Combobox(top, textvariable=self.u_kind, values=('items', 'magic', 'abilities', 'effect', 'formation', 'op'),
                     width=10, state='readonly').pack(side='left')
        self.u_key = tk.StringVar()
        ue = ttk.Entry(top, textvariable=self.u_key, width=12)
        ue.pack(side='left', padx=2)
        ue.bind('<Return>', lambda _e: self._find_usage())
        ttk.Button(top, text='find', command=self._find_usage).pack(side='left')
        ttk.Label(top, text='(effect: bank/entry, op: 0x25)', foreground='#777').pack(side='left', padx=4)
        self.e_note = ttk.Label(top, text='', foreground='#555')
        self.e_note.pack(side='left', padx=8)

        pw = ttk.Panedwindow(f, orient='horizontal')
        pw.pack(fill='both', expand=True)
        lf = ttk.Frame(pw)
        self.e_maps = ttk.Treeview(lf, show='tree', selectmode='browse')
        ys = ttk.Scrollbar(lf, orient='vertical', command=self.e_maps.yview)
        self.e_maps.configure(yscrollcommand=ys.set)
        self.e_maps.pack(side='left', fill='both', expand=True)
        ys.pack(side='left', fill='y')
        self.e_maps.bind('<<TreeviewSelect>>', lambda _e: self._load_map())
        pw.add(lf, weight=1)

        mid = ttk.Frame(pw)
        self.e_pk = ttk.Treeview(mid, columns=('op', 'text'), show='tree headings', selectmode='browse')
        self.e_pk.heading('#0', text='event / script / packet')
        self.e_pk.column('#0', width=170, stretch=False)
        self.e_pk.heading('op', text='op')
        self.e_pk.column('op', width=40, stretch=False)
        self.e_pk.heading('text', text='packet')
        self.e_pk.column('text', width=520)
        self.e_pk.tag_configure('linked', foreground='#1f5fbf')
        self.e_pk.tag_configure('hit', background='#ffd966')
        ys2 = ttk.Scrollbar(mid, orient='vertical', command=self.e_pk.yview)
        self.e_pk.configure(yscrollcommand=ys2.set)
        self.e_pk.pack(side='left', fill='both', expand=True)
        ys2.pack(side='left', fill='y')
        self.e_pk.bind('<<TreeviewSelect>>', lambda _e: self._show_links())
        pw.add(mid, weight=4)

        right = ttk.Notebook(pw)
        lk = ttk.Frame(right)
        self.e_links = ttk.Treeview(lk, show='tree', selectmode='browse')
        self.e_links.pack(fill='both', expand=True)
        self.e_links.bind('<Double-1>', lambda _e: self._follow_link())
        ttk.Label(lk, text='double-click: open in Data Browser / Effect Player', foreground='#777').pack(anchor='w')
        right.add(lk, text='Links')
        uf = ttk.Frame(right)
        self.e_usage = ttk.Treeview(uf, show='tree', selectmode='browse')
        self.e_usage.pack(fill='both', expand=True)
        self.e_usage.bind('<Double-1>', lambda _e: self._open_usage())
        right.add(uf, text='Usage')
        self.e_right = right
        pw.add(right, weight=2)

    def _load_maps(self):
        self.e_maps.delete(*self.e_maps.get_children())
        self.e_note.config(text='indexing map packs…')
        box = {}

        def work():
            try:
                box['maps'] = self.ev.maps()
            except Exception as e:
                box['err'] = e
        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.after(100, poll)
                return
            if 'err' in box:
                self.e_note.config(text=f'{type(box["err"]).__name__}: {box["err"]}')
                return
            groups = {}
            for g, p, m in box['maps']:
                if g not in groups:
                    groups[g] = self.e_maps.insert('', 'end', iid=f'g{g}', text=f'group {g}')
                self.e_maps.insert(groups[g], 'end', iid=f'{g}/{m}', text=f'map {m}  (pack {p})')
            self.e_note.config(text=f'{len(box["maps"])} maps')
        poll()

    def _load_map(self, hit=None):
        hit = hit or getattr(self, '_pending_hit', None)
        self._pending_hit = None
        sel = self.e_maps.selection()
        if not sel or '/' not in sel[0]:
            return
        g, m = map(int, sel[0].split('/'))
        self.cur_map = (g, m)
        res = self.ev.events(g, m)
        self.e_pk.delete(*self.e_pk.get_children())
        self._pk_links = {}
        for ei, evd in enumerate(res.get('events') or []):
            en = self.e_pk.insert('', 'end', iid=f'e{ei}', open=bool(hit and hit[0] == ei),
                                  text=f'event {ei} id {evd["event_id"]:#x}', values=('', f'type {evd["type"]} boot {evd["boot"]:#x} '
                                  f'chara {evd["chara_img"]}/{evd["chara_var"]} scripts {len(evd["scripts"])}'))
            for si, s in enumerate(evd['scripts']):
                pk = self.ev.packets([s])[0]
                iid = f'e{ei}s{si}'
                tags = ('linked',) if pk.links else ()
                if hit and hit == (ei, si):
                    tags += ('hit',)
                self.e_pk.insert(en, 'end', iid=iid, text=f'  script {si}',
                                 values=(f'{pk.op:02x}' if pk.op >= 0 else '', pk.text), tags=tags)
                self._pk_links[iid] = pk.links
        if hit:
            iid = f'e{hit[0]}s{hit[1]}'
            if self.e_pk.exists(iid):
                self.e_pk.selection_set(iid)
                self.e_pk.see(iid)

    def _show_links(self):
        self.e_links.delete(*self.e_links.get_children())
        sel = self.e_pk.selection()
        self._link_targets = {}
        for k, (label, kind, key) in enumerate(self._pk_links.get(sel[0], []) if sel else []):
            self.e_links.insert('', 'end', iid=f'{k}', text=label)
            self._link_targets[f'{k}'] = (kind, key)
        if self._pk_links.get(sel[0] if sel else None):
            self.e_right.select(0)

    def _follow_link(self):
        sel = self.e_links.selection()
        if not sel or self.app is None:
            return
        kind, key = self._link_targets[sel[0]]
        if kind == 'effect':
            from ..effects.tab import EffectPlayerTab
            t = self.app.open_view(EffectPlayerTab)
            if t is not None:
                t.goto(*key)
        elif kind in ('items', 'magic', 'abilities'):
            from ..browser.tab import DataBrowserTab
            t = self.app.open_view(DataBrowserTab)
            if t is not None:
                t.goto(kind, key)

    def _find_usage(self):
        k, q = self.u_kind.get(), self.u_key.get().strip()
        try:
            if k == 'effect':
                b, e = q.replace(',', '/').split('/')
                key = ('effect', (int(b, 0), int(e, 0)))
            elif k == 'op':
                key = ('op', int(q, 16) if not q.startswith('0x') else int(q, 0))
            else:
                key = (k, int(q, 0))
        except ValueError:
            self.e_note.config(text='bad key')
            return
        self.e_note.config(text='building usage index (first time only)…')
        self.update_idletasks()
        hits = self.ev.usage_index().get(key, [])
        self.e_usage.delete(*self.e_usage.get_children())
        for n, (g, m, ei, si) in enumerate(hits):
            self.e_usage.insert('', 'end', iid=str(n), text=f'group {g} map {m}  event {ei} script {si}',
                                tags=(f'{g}:{m}:{ei}:{si}',))
        self.e_note.config(text=f'{len(hits)} use(s) of {key}')
        self.e_right.select(1)

    def _open_usage(self):
        sel = self.e_usage.selection()
        if not sel:
            return
        g, m, ei, si = map(int, self.e_usage.item(sel[0], 'tags')[0].split(':'))
        iid = f'{g}/{m}'
        if self.e_maps.exists(iid):
            self.e_maps.item(f'g{g}', open=True)
            self.e_maps.see(iid)
            if self.e_maps.selection() == (iid,):
                self._load_map(hit=(ei, si))
            else:
                self._pending_hit = (ei, si)
                self.e_maps.selection_set(iid)
