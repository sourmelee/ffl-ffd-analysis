"""Effect Player — plays ``btlefc_sp.dat`` records through the executable models
(``keyframe.set_view_param`` → ``keyframe.draw_ops`` → ``render``) with a per-layer inspector.

Everything shown is derived from the models, not from a second implementation: the frame's
KeyFrameParams, the exact draw stream the ARM oracle is compared against, and the preview
rasterised from that stream (nearest-neighbour, integer zoom only)."""
from __future__ import annotations

import os
import struct
import time

from ..gui_stub import tk, ttk, filedialog, messagebox, ImageTk
from ..gui_core.base import TabBase
from ..services.assets import AssetSource, default_raw_dir
from ..services import effects as S

BGS = {'dark': (0.10, 0.10, 0.12), 'black': (0.0, 0.0, 0.0), 'grey': (0.5, 0.5, 0.5), 'white': (1.0, 1.0, 1.0)}


class EffectPlayerTab(TabBase):
    LABEL = "Effect Player"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.raw_dir = default_raw_dir()
        self.sess = None
        self.frame = 0
        self.playing = False
        self._after = None
        self._photo = None
        self._pre_job = None
        self._pre_generation = 0
        self.hidden = set()
        self._build()
        self.on_data_change()

    # ------------------------------------------------------------------ UI
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill='x', padx=6, pady=(6, 2))
        ttk.Button(top, text='Raw folder…', command=self._choose_dir).pack(side='left')
        self.src_lbl = ttk.Label(top, text='', foreground='#555')
        self.src_lbl.pack(side='left', padx=8)
        self.sine_lbl = ttk.Label(top, text='', foreground='#a40')
        self.sine_lbl.pack(side='right')

        body = ttk.Panedwindow(self, orient='horizontal')
        body.pack(fill='both', expand=True, padx=6, pady=4)

        # left: record browser
        left = ttk.Frame(body)
        self.filter_var = tk.StringVar()
        fe = ttk.Entry(left, textvariable=self.filter_var)
        fe.pack(fill='x')
        fe.bind('<KeyRelease>', lambda _e: self._fill_records())
        self.rec = ttk.Treeview(left, columns=('info',), show='tree headings', selectmode='browse', height=20)
        self.rec.heading('#0', text='bank / entry')
        self.rec.heading('info', text='duration, layers')
        self.rec.column('#0', width=80, stretch=False)
        self.rec.column('info', width=150)
        sb = ttk.Scrollbar(left, orient='vertical', command=self.rec.yview)
        self.rec.configure(yscrollcommand=sb.set)
        self.rec.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.rec.bind('<<TreeviewSelect>>', self._on_record)
        body.add(left, weight=1)

        # centre: viewport + transport + scene controls
        mid = ttk.Frame(body)
        cf = ttk.Frame(mid)
        cf.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(cf, width=640, height=384, background='#1a1a1f', highlightthickness=0)
        xs = ttk.Scrollbar(cf, orient='horizontal', command=self.canvas.xview)
        ys = ttk.Scrollbar(cf, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        ys.grid(row=0, column=1, sticky='ns')
        xs.grid(row=1, column=0, sticky='ew')
        cf.rowconfigure(0, weight=1)
        cf.columnconfigure(0, weight=1)
        self.canvas.bind('<Button-1>', lambda e: self._drag_obj(e, 0))
        self.canvas.bind('<B1-Motion>', lambda e: self._drag_obj(e, 0))
        self.canvas.bind('<Button-3>', lambda e: self._drag_obj(e, 1))
        self.canvas.bind('<B3-Motion>', lambda e: self._drag_obj(e, 1))
        tr = ttk.Frame(mid)
        tr.pack(fill='x', pady=2)
        for txt, cmd in (('|◀', lambda: self._seek(0)), ('◀', lambda: self._seek(self.frame - 1)),
                         ('▶ / ❚❚', self._toggle), ('▶|', lambda: self._seek(self.frame + 1))):
            ttk.Button(tr, text=txt, width=6, command=cmd).pack(side='left')
        self.frame_var = tk.IntVar(value=0)
        self.slider = ttk.Scale(tr, from_=0, to=1, orient='horizontal',
                                command=lambda v: self._seek(int(float(v)), from_slider=True))
        self.slider.pack(side='left', fill='x', expand=True, padx=6)
        self.frame_lbl = ttk.Label(tr, text='0 / 0', width=12)
        self.frame_lbl.pack(side='left')

        opt = ttk.Frame(mid)
        opt.pack(fill='x')
        self.fps = tk.IntVar(value=30)
        ttk.Label(opt, text='fps').pack(side='left')
        ttk.Combobox(opt, textvariable=self.fps, values=(10, 15, 30, 60), width=4, state='readonly').pack(side='left')
        self.loop = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text='loop', variable=self.loop).pack(side='left', padx=4)
        self.zoom = tk.IntVar(value=1)
        ttk.Label(opt, text='zoom').pack(side='left')
        ttk.Combobox(opt, textvariable=self.zoom, values=(1, 2, 3), width=3, state='readonly').pack(side='left')
        self.bg = tk.StringVar(value='dark')
        ttk.Label(opt, text='bg').pack(side='left', padx=(6, 0))
        cb = ttk.Combobox(opt, textvariable=self.bg, values=list(BGS), width=6, state='readonly')
        cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda _e: self._redraw())
        self.flip = tk.IntVar(value=0)
        ttk.Label(opt, text='flip').pack(side='left', padx=(6, 0))
        fb = ttk.Combobox(opt, textvariable=self.flip, values=tuple(range(8)), width=3, state='readonly')
        fb.pack(side='left')
        fb.bind('<<ComboboxSelected>>', lambda _e: self._redraw())
        self.show_obj = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text='objects', variable=self.show_obj, command=self._redraw).pack(side='left', padx=4)
        ttk.Button(opt, text='PNG…', command=self._export_png).pack(side='right')
        ttk.Button(opt, text='Pre-render', command=self._prerender).pack(side='right', padx=2)
        ttk.Button(opt, text='Sheet…', command=self._export_sheet).pack(side='right', padx=2)
        ttk.Label(mid, text='left-drag = base object, right-drag = target object (screen px)',
                  foreground='#777').pack(anchor='w')
        self.stat_lbl = ttk.Label(mid, text='', foreground='#555')
        self.stat_lbl.pack(anchor='w')
        body.add(mid, weight=3)

        # right: inspector
        right = self.inspector = ttk.Notebook(body)
        right.bind('<<NotebookTabChanged>>', lambda _e: self._refresh_inspector())
        lf = ttk.Frame(right)
        cols = ('kind', 'src', 'vis', 'blend', 'pos', 'rot', 'scale', 'rgba')
        self.lay = ttk.Treeview(lf, columns=cols, show='tree headings', selectmode='browse')
        self.lay.heading('#0', text='#')
        self.lay.column('#0', width=46, stretch=False)
        for c, w in zip(cols, (70, 110, 34, 60, 110, 50, 80, 110)):
            self.lay.heading(c, text=c)
            self.lay.column(c, width=w, stretch=c == 'src')
        self.lay.pack(fill='both', expand=True)
        self.lay.bind('<<TreeviewSelect>>', self._on_layer_select)
        lb = ttk.Frame(lf)
        lb.pack(fill='x')
        ttk.Button(lb, text='hide / show', command=self._toggle_hidden).pack(side='left')
        self.solo = tk.BooleanVar(value=False)
        ttk.Checkbutton(lb, text='solo selected', variable=self.solo, command=self._redraw).pack(side='left', padx=4)
        right.add(lf, text='Layers')
        self.kfp = tk.Text(right, width=48, font=('Consolas', 9), wrap='none')
        right.add(self.kfp, text='KeyFrameParam')
        self.ops = tk.Text(right, width=48, font=('Consolas', 9), wrap='none')
        right.add(self.ops, text='Draw stream')
        self.anm = tk.Text(right, width=48, font=('Consolas', 9), wrap='none')
        right.add(self.anm, text='Animation')
        body.add(right, weight=2)
        self._body = body
        self.after(80, self._init_sashes)

    def _init_sashes(self):
        try:
            self._body.sashpos(0, 250)
            self._body.sashpos(1, 250 + 670)
        except Exception:
            pass

    # --------------------------------------------------------------- data
    def on_data_change(self):
        self.on_hide()
        self._last = None
        self._photo = None
        self.canvas.delete('all')
        self.lay.delete(*self.lay.get_children())
        for text in (self.kfp,self.ops,self.anm):
            text.delete('1.0','end')
        src = AssetSource(self.data, self.raw_dir)
        try:
            self.sess = S.EffectSession(src)
        except FileNotFoundError as e:
            self.sess = None
            self.src_lbl.config(text=f'{e} — load an .obb or choose the raw_obb folder')
            self.rec.delete(*self.rec.get_children())
            return
        self.src_lbl.config(text=src.describe())
        self.sine_lbl.config(text='' if self.sess.sine_exact else
                             'sine table approximated (libjniproxy.so not found: set FFD_LIBJNIPROXY)')
        self._summaries = {}
        self._fill_records()

    def _choose_dir(self):
        d = filedialog.askdirectory(title='Folder with btlefc_sp.dat / btlanm_sp.dat / efcimg*.dat')
        if d:
            self.raw_dir = d
            self.on_data_change()

    def _fill_records(self):
        if self.sess is None:
            return
        flt = self.filter_var.get().strip().lower()
        self.rec.delete(*self.rec.get_children())
        for b, n in self.sess.index():
            node = self.rec.insert('', 'end', iid=f'b{b}', text=f'bank {b}', values=(f'{n} entries',),
                                   open=bool(flt))
            for e in range(n):
                key = (b, e)
                if key not in self._summaries:
                    try:
                        self._summaries[key] = self.sess.summary(b, e)
                    except Exception as ex:
                        self._summaries[key] = f'! {type(ex).__name__}'
                label = f'{b}/{e}'
                if flt and flt not in label and flt not in self._summaries[key].lower():
                    continue
                self.rec.insert(node, 'end', iid=f'{b}/{e}', text=label, values=(self._summaries[key],))

    def goto(self, bank, entry):
        """Select effect ``bank/entry`` (cross-view jumps, e.g. from an event's opcode 0x25)."""
        iid = f'{bank}/{entry}'
        if self.filter_var.get():
            self.filter_var.set('')
            self._fill_records()
        if self.rec.exists(iid):
            self.rec.item(f'b{bank}', open=True)
            self.rec.see(iid)
            self.rec.selection_set(iid)

    def _on_record(self, _e=None):
        sel = self.rec.selection()
        if not sel or '/' not in sel[0]:
            return
        b, e = map(int, sel[0].split('/'))
        self.on_hide()
        self.sess.load(b, e)
        self.hidden = set()
        self.slider.configure(to=max(1, self.sess.duration))
        self._seek(0)

    # ---------------------------------------------------------- transport
    def _toggle(self):
        self.playing = not self.playing
        if self.playing:
            self._tick()

    def _tick(self):
        if not self.playing or self.sess is None or self.sess.bank is None:
            self.playing = False
            return
        t0 = time.perf_counter()
        nxt = self.frame + 1
        if nxt >= max(1, self.sess.duration):
            if not self.loop.get():
                self.playing = False
                return
            nxt = 0
        self._seek(nxt)
        spent = int((time.perf_counter() - t0) * 1000)
        self._after = self.after(max(1, 1000 // max(1, self.fps.get()) - spent), self._tick)

    def _seek(self, n, from_slider=False):
        if self.sess is None or self.sess.bank is None:
            return
        n = max(0, min(n, max(0, self.sess.duration - 1)))
        if from_slider and n == self.frame:
            return
        self.frame = n
        if not from_slider:
            self.slider.set(n)
        self._redraw()

    def _drag_obj(self, e, which):
        if self.sess is None:
            return
        z = max(1, self.zoom.get())
        pos = [float(self.canvas.canvasx(e.x) // z), float(self.canvas.canvasy(e.y) // z)]
        if which == 0:
            self.sess.base_pos = pos
        else:
            self.sess.target_pos = pos
        self.sess.reset()           # anchors are captured per tick from the objects
        self._redraw()

    # ------------------------------------------------------------ drawing
    def _redraw(self):
        s = self.sess
        if s is None or s.bank is None:
            return
        s.bg = BGS.get(self.bg.get(), BGS['dark'])
        if s.flip != self.flip.get():
            s.flip = self.flip.get()
        sel = self._sel_layer()
        solo = sel if (self.solo.get() and sel is not None) else None
        self._rendered_sel = sel
        z = max(1, self.zoom.get())
        r = s.render(self.frame, zoom=z, hide=self.hidden, solo=solo)
        self._last = r
        self._photo = ImageTk.PhotoImage(r.image)
        self.canvas.delete('all')
        self.canvas.config(scrollregion=(0, 0, r.image.width, r.image.height))
        self.canvas.create_image(0, 0, image=self._photo, anchor='nw')
        if self.show_obj.get():
            for (x0, y0, x1, y1), col, name in zip(s.objects_screen(), ('#4f4', '#f84'), ('base', 'target')):
                self.canvas.create_rectangle(x0 * z, y0 * z, x1 * z, y1 * z, outline=col, dash=(3, 2))
                self.canvas.create_text(x0 * z, y0 * z - 2, text=name, fill=col, anchor='sw', font=('TkDefaultFont', 8))
        self.frame_lbl.config(text=f'{self.frame} / {s.duration}')
        miss = f", missing textures {r.stats['missing']}" if r.stats.get('missing') else ''
        self.stat_lbl.config(text=f"effect {s.bank}/{s.entry}: {r.stats['quads']} quads, "
                                  f"{r.stats['pixels']} px{miss}" + ('  |  ' + '; '.join(r.notes) if r.notes else ''))
        self._refresh_inspector()

    def _refresh_inspector(self):
        r = getattr(self, '_last', None)
        if r is None or self.sess is None:
            return
        page = self.inspector.index('current')
        if page == 0:
            self._fill_layers(r)
        elif page == 2:
            self.ops.delete('1.0','end')
            self.ops.insert('end','\n'.join(_fmt_op(o) for o in self.sess.annotate(r.ops)))
        else:
            self._fill_detail()

    def _sel_layer(self):
        sel = self.lay.selection()
        return int(sel[0]) if sel else None

    def _fill_layers(self, r):
        keep = self._sel_layer()
        valid = {str(L.index) for L in self.sess.layers}
        for old in self.lay.get_children():
            if old not in valid:
                self.lay.delete(old)
        for L in self.sess.layers:
            kb = r.kps[L.index]
            vis = struct.unpack_from('<i', kb, 0)[0]
            f = lambda o, n: struct.unpack_from(f'<{n}f', kb, o)
            if L.type != 0:
                vals = ('event', str(L.raw[1:4]), '', '', '', '', '', '')
            else:
                vals = (S.KIND_NAMES.get(L.kind, L.kind), L.label.split(' ', 2)[-1],
                        'Y' if vis == 1 else '', S.BLEND_NAMES.get(struct.unpack_from('<i', kb, 0x7c)[0], '?'),
                        '%.1f,%.1f' % f(0xa4, 2), '%.1f' % f(0x5c, 1), '%.2f,%.2f' % f(0x60, 2),
                        ','.join('%.2f' % v for v in f(0x6c, 4)))
            tag = ('hidden',) if L.index in self.hidden else ()
            if self.lay.exists(str(L.index)):
                self.lay.item(str(L.index), values=vals, tags=tag)
            else:
                self.lay.insert('', 'end', iid=str(L.index), text=str(L.index), values=vals, tags=tag)
        self.lay.tag_configure('hidden', foreground='#999')
        if keep is not None and self.lay.exists(str(keep)) and self._sel_layer() != keep:
            self.lay.selection_set(str(keep))

    def _fill_detail(self):
        li = self._sel_layer()
        r = getattr(self, '_last', None)
        self.kfp.delete('1.0', 'end')
        self.anm.delete('1.0', 'end')
        if li is None or r is None:
            return
        L = self.sess.layers[li]
        kb = r.kps[li]
        lines = [f'layer {li}: {L.label}', f'record {L.raw}', '']
        lines += [f'+0x{o:02x} {n:<13} {v}' for o, n, v in S.decode_kfp(kb)]
        lines += ['', 'raw:'] + [f'+0x{i:02x} {kb[i:i + 16].hex(" ")}' for i in range(0, len(kb), 16)]
        self.kfp.insert('end', '\n'.join(lines))
        if L.anime is not None:
            a = L.anime
            out = [f'btlanm {L.a}/{L.b}: {a.n_anims} animations, {a.n_sprites} sprites, textures {a.bindings}', '']
            aid = struct.unpack_from('<h', kb, 6)[0]
            for i in range(a.n_anims):
                nk, fk, nl, fl = a.anim(i)
                mark = '▶' if i == aid else ' '
                out.append(f'{mark} anim {i}: {nk} keys @{fk}, {nl} loops @{fl}, {a.total_duration(i)}f')
            fr = struct.unpack_from('<h', kb, 8)[0]
            out += ['', f'parts of anim {aid} at frame {fr}:']
            out += [f'  img {p.image} uv ({p.u},{p.v}) {p.w}×{p.h} at ({p.x},{p.y}) rot {p.rot:g} '
                    f'orient {p.orient} rgba {p.rgba}' for p in a.draw(aid, fr)]
            self.anm.insert('end', '\n'.join(out))

    def _on_layer_select(self, _e=None):
        if self.solo.get() and self._sel_layer() != getattr(self, '_rendered_sel', None):
            self._redraw()
        else:
            self._fill_detail()

    def _toggle_hidden(self):
        li = self._sel_layer()
        if li is None:
            return
        self.hidden ^= {li}
        self._redraw()

    def _cancel_prerender(self):
        self._pre_generation += 1
        if self._pre_job:
            self.after_cancel(self._pre_job)
            self._pre_job = None

    def on_hide(self):
        self.playing = False
        if self._after:
            self.after_cancel(self._after)
            self._after = None
        self._cancel_prerender()

    def _prerender(self, start=0, token=None):
        s = self.sess
        if s is None or s.bank is None:
            return
        if token is None:
            self._cancel_prerender()
            token = self._pre_generation
        self._pre_job = None
        if token != self._pre_generation:
            return
        z = max(1,self.zoom.get())
        capacity = min(s.cache_limit,s._cache.max_bytes // (s.w*s.h*z*z*4+4096))
        limit = min(s.duration,max(1,capacity))
        solo = self._sel_layer() if self.solo.get() else None
        end = min(limit,start+1)
        for f in range(start,end):
            s.render(f,zoom=z,hide=self.hidden,solo=solo)
        self.stat_lbl.config(text=f'pre-rendering {end}/{limit}; bounded 64 MiB frame cache')
        if end < limit:
            self._pre_job = self.after(1,lambda: self._prerender(end,token))
        else:
            self.stat_lbl.config(text=f'Buffered {limit}/{s.duration} frames; {s._cache.bytes/1048576:.1f} MiB. Remaining frames render on demand.')

    # ------------------------------------------------------------- export
    def _export_png(self):
        if getattr(self, '_last', None) is None:
            return
        s = self.sess
        p = filedialog.asksaveasfilename(defaultextension='.png', initialfile=f'efc_{s.bank}_{s.entry}_f{self.frame}.png')
        if p:
            self._last.image.save(p)

    def _export_sheet(self):
        s = self.sess
        if s is None or s.bank is None:
            return
        p = filedialog.asksaveasfilename(defaultextension='.png', initialfile=f'efc_{s.bank}_{s.entry}_sheet.png')
        if not p:
            return
        from PIL import Image
        step = max(1, s.duration // 12)
        frames = list(range(0, max(1, s.duration), step))[:12]
        solo = self._sel_layer() if self.solo.get() else None
        ims = [s.render(f, hide=self.hidden, solo=solo).image for f in frames]
        cols = 4
        sheet = Image.new('RGB', (s.w * cols, s.h * ((len(ims) + cols - 1) // cols)))
        for i, im in enumerate(ims):
            sheet.paste(im, ((i % cols) * s.w, (i // cols) * s.h))
        sheet.save(p)
        self._seek(self.frame)


def _fmt_op(o):
    k = o[0]
    args = ', '.join(f'{v:.3f}' if isinstance(v, float) else (f'0x{v:08x}' if isinstance(v, int) and v > 0xffff else str(v))
                     for v in o[1:])
    return f'{k}({args})'
