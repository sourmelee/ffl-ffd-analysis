"""Effect Ports — the Ports view for battle effects (:mod:`ffd.ports.effects`).

* **Left:** the Mobile effects of a source (bank / entry, layers, frames) and the Android
  record of the same id.
* **Centre:** animated previews, frame by frame: the Mobile effect (jar-exact model, 2x), the
  converted Android record and the Android original (both through FFOracle's Android effect
  model).  Actors are not drawn; the kept Android layers (events, the acting characters,
  weapons) are left out of the converted row.
* **Right:** target record, palette variant, what to keep from the Android record, then
  *Add to set* (or a whole bank / every shared id at once).  The items join the port set the
  Port Builder shows and Port Output writes.
"""

from __future__ import annotations

import copy
import queue
import threading
import traceback

from ..gui_stub import tk, ttk, messagebox
from ..gui_core.base import TabBase
from .model import PortItem, DEFAULTS
from .session import get_session

KEEP = (("events", "event layers (sound, hits)"), ("actors", "character / target movement"),
        ("weapons", "weapon swings (the Mobile ones when the weapon port is in the set)"))


class EffectPortTab(TabBase):
    LABEL = "Effect Ports"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._refresh_items)
        self.rows = {}               # preview rows
        self.frame = 0
        self.playing = False
        self._job = 0
        self._meta = {}
        self.editing = None
        self.current = None          # PortItem being previewed
        self._results = queue.Queue()
        self._build()
        self._refresh_items()
        self.after_idle(self._reload)

    # ------------------------------------------------------------------ layout
    def _build(self):
        hp = ttk.Panedwindow(self, orient="horizontal")
        hp.pack(fill="both", expand=True, padx=6, pady=6)
        left = ttk.Frame(hp)
        hp.add(left, weight=1)
        row = ttk.Frame(left)
        row.pack(fill="x")
        self.slot_var = tk.StringVar()
        self.slot_cb = ttk.Combobox(row, textvariable=self.slot_var, state="readonly", width=22)
        self.slot_cb.pack(side="left")
        self.slot_cb.bind("<<ComboboxSelected>>", lambda _e: self._reload())
        ttk.Button(row, text="↻", width=3, command=lambda: (self.sess._data_changed(), self._reload())).pack(
            side="left", padx=2)
        self.tree = ttk.Treeview(left, columns=("info", "android"), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="effect")
        self.tree.heading("info", text="layers / frames")
        self.tree.heading("android", text="Android")
        self.tree.column("#0", width=90)
        self.tree.column("info", width=100)
        self.tree.column("android", width=110)
        ys = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        mid = ttk.Frame(hp)
        hp.add(mid, weight=3)
        bar = ttk.Frame(mid)
        bar.pack(side="bottom", fill="x", pady=2)
        self.play_btn = ttk.Button(bar, text="▶", width=3, command=self._toggle_play)
        self.play_btn.pack(side="left")
        ttk.Button(bar, text="◀", width=3, command=lambda: self._step(-1)).pack(side="left")
        ttk.Button(bar, text="▶|", width=3, command=lambda: self._step(1)).pack(side="left")
        self.scale = ttk.Scale(bar, from_=0, to=1, orient="horizontal", command=self._on_scale)
        self.scale.pack(side="left", fill="x", expand=True, padx=6)
        self.frame_lbl = ttk.Label(bar, text="", width=28)
        self.frame_lbl.pack(side="left")
        self.zoom_var = tk.StringVar(value="50%")
        zc = ttk.Combobox(bar, textvariable=self.zoom_var, values=("50%", "100%"), state="readonly", width=6)
        zc.pack(side="left", padx=4)
        zc.bind("<<ComboboxSelected>>", lambda _e: self._show())
        body = ttk.Frame(mid)
        body.pack(fill="both", expand=True)
        self.view = tk.Canvas(body, bg="#202024", highlightthickness=0)
        vs = ttk.Scrollbar(body, orient="vertical", command=self.view.yview)
        hs = ttk.Scrollbar(body, orient="horizontal", command=self.view.xview)
        self.view.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.view.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self._photos = []

        right = ttk.Frame(hp)
        hp.add(right, weight=1)
        self._build_form(right)

    def _build_form(self, f):
        r = 0
        self.v = {}

        def lab(text, bold=False):
            nonlocal r
            ttk.Label(f, text=text, font=("TkDefaultFont", 9, "bold") if bold else None).grid(
                row=r, column=0, columnspan=2, sticky="w", pady=(6 if bold else 0, 0))
            r += 1

        def row(text, w):
            nonlocal r
            ttk.Label(f, text=text).grid(row=r, column=0, sticky="w", padx=2, pady=1)
            w.grid(row=r, column=1, sticky="ew", padx=2, pady=1)
            r += 1

        lab("Target (Android btlefc_sp)", True)
        self.v["mode"] = tk.StringVar(value="replace")
        row("mode", ttk.Combobox(f, textvariable=self.v["mode"], values=("replace", "add"), state="readonly",
                                 width=10))
        self.v["bank"] = tk.StringVar(value="0")
        row("bank", ttk.Spinbox(f, from_=0, to=7, textvariable=self.v["bank"], width=8))
        self.v["entry"] = tk.StringVar(value="0")
        row("entry", ttk.Spinbox(f, from_=0, to=999, textvariable=self.v["entry"], width=8))
        lab("Source", True)
        self.v["variant"] = tk.StringVar(value="-1")
        row("palette variant", ttk.Spinbox(f, from_=-1, to=31, textvariable=self.v["variant"], width=8))
        lab("Keep from the Android record", True)
        for key, text in KEEP:
            self.v[key] = tk.BooleanVar(value=True)
            ttk.Checkbutton(f, text=text, variable=self.v[key]).grid(row=r, column=0, columnspan=2, sticky="w")
            r += 1
        self.v["keep_variants"] = tk.StringVar(value="auto")
        row("variant colours", ttk.Combobox(f, textvariable=self.v["keep_variants"], values=("auto", "keep", "drop"),
                                            state="readonly", width=8))
        lab("Motion", True)
        self.v["smooth"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="interpolate between Mobile frames", variable=self.v["smooth"]).grid(
            row=r, column=0, columnspan=2, sticky="w"); r += 1
        bar = ttk.Frame(f)
        bar.grid(row=r, column=0, columnspan=2, sticky="ew", pady=6); r += 1
        ttk.Button(bar, text="Preview", command=self._render).pack(side="left", padx=1)
        ttk.Button(bar, text="Add to set", command=self._add).pack(side="left", padx=1)
        self.update_btn = ttk.Button(bar, text="Update item", command=self._update, state="disabled")
        self.update_btn.pack(side="left", padx=1)
        bar2 = ttk.Frame(f)
        bar2.grid(row=r, column=0, columnspan=2, sticky="ew"); r += 1
        ttk.Button(bar2, text="Add this bank", command=lambda: self._add_many(bank_only=True)).pack(side="left", padx=1)
        ttk.Button(bar2, text="Add all shared ids", command=lambda: self._add_many(bank_only=False)).pack(
            side="left", padx=1)
        self.msg = ttk.Label(f, text="", wraplength=280, justify="left", foreground="#555")
        self.msg.grid(row=r, column=0, columnspan=2, sticky="w"); r += 1
        lab("Effects in the port set", True)
        self.items = ttk.Treeview(f, columns=("item",), show="headings", height=8, selectmode="extended")
        self.items.heading("item", text="item")
        self.items.column("item", width=270)
        self.items.grid(row=r, column=0, columnspan=2, sticky="nsew"); r += 1
        self.items.bind("<Double-1>", lambda _e: self._edit())
        b3 = ttk.Frame(f)
        b3.grid(row=r, column=0, columnspan=2, sticky="ew"); r += 1
        ttk.Button(b3, text="Edit", command=self._edit).pack(side="left", padx=1)
        ttk.Button(b3, text="Remove", command=self._remove).pack(side="left", padx=1)
        f.grid_columnconfigure(1, weight=1)

    # ------------------------------------------------------------------ data
    def on_data_change(self):
        if hasattr(self, "tree"):
            self.after_idle(self._reload)

    def _android_archive(self):
        from ..effects.archive import Archive
        b = self.sess.base().file("btlefc_sp.dat")
        return Archive(b) if b else None

    def _reload(self):
        try:
            src = self.sess.sources()
        except Exception as e:
            self.msg.configure(text=f"sources: {e}")
            return
        slots = [s for s in src.labels() if "btlefc.dat" in src.files(s)]
        self.slot_cb.configure(values=slots)
        if self.slot_var.get() not in slots:
            loaded = [s for s in slots if s in (getattr(self.data, "sp_slots", None) or {})]
            self.slot_var.set((loaded or slots or [""])[0])
        self.tree.delete(*self.tree.get_children())
        self._meta.clear()
        slot = self.slot_var.get()
        if not slot:
            self.msg.configure(text="no Mobile chapter with battle effects is loaded")
            return
        try:
            arc = self._android_archive()
        except Exception:
            arc = None
        from ..mobile.effects import parse_record
        files = src.files(slot)
        banks = {}
        for b, e, nv in src.effects(slot):
            if b not in banks:
                banks[b] = self.tree.insert("", "end", text=f"bank {b}", open=False, values=("", ""))
            rec = parse_record(files["btlefc.dat"], b, e)
            has = arc is not None and b < arc.bank_count() and e < arc.entry_count(b)
            iid = self.tree.insert(banks[b], "end", text=f"{b}:{e}",
                                   values=(f"{len(rec.layers)} / {rec.duration}" + (f"  {nv} pal" if nv else ""),
                                           f"{b}:{e}" if has else "(new)"))
            self._meta[iid] = (slot, b, e, nv, has)

    # ------------------------------------------------------------------ selection
    def _on_select(self, _e=None):
        sel = self.tree.selection()
        if not sel or sel[0] not in self._meta:
            return
        slot, b, e, nv, has = self._meta[sel[0]]
        self.editing = None
        self.update_btn.configure(state="disabled")
        self._load(PortItem("effect", {"slot": slot, "bank": b, "entry": e, "variant": -1},
                            {"bank": b, "entry": e if has else None, "mode": "replace" if has else "add"}))

    def _load(self, it: PortItem):
        o = copy.deepcopy(DEFAULTS["effect"])
        o.update(it.options or {})
        self.current = it
        t = it.target
        self.v["mode"].set(t.get("mode", "replace"))
        self.v["bank"].set(str(t.get("bank", it.source.get("bank", 0))))
        self.v["entry"].set("" if t.get("entry") is None else str(t.get("entry")))
        self.v["variant"].set(str(it.source.get("variant", -1)))
        for key, _txt in KEEP:
            self.v[key].set(key in (o.get("keep") or ()))
        kv = o.get("keep_variants", "auto")
        self.v["keep_variants"].set("auto" if kv in ("auto", None) else ("keep" if kv else "drop"))
        self.v["smooth"].set(bool(o.get("smooth", False)))
        self._render()

    def _collect(self) -> PortItem:
        it = copy.deepcopy(self.current)
        mode = self.v["mode"].get()
        ent = self.v["entry"].get().strip()
        it.target = {"bank": int(self.v["bank"].get() or 0), "mode": mode,
                     "entry": None if (mode == "add" or ent in ("", "*")) else int(ent)}
        it.source["variant"] = int(self.v["variant"].get() or -1)
        it.options = {"keep": [k for k, _t in KEEP if self.v[k].get()],
                      "keep_variants": self._kv(),
                      "smooth": bool(self.v["smooth"].get())}
        return it

    def _kv(self):
        return {"keep": True, "drop": False}.get(self.v["keep_variants"].get(), "auto")

    # ------------------------------------------------------------------ preview
    def _render(self):
        if self.current is None:
            return
        try:
            it = self._collect()
        except Exception as e:
            self.msg.configure(text=f"options: {e}")
            return
        self._job += 1
        job = self._job
        self.msg.configure(text="rendering…")
        threading.Thread(target=self._render_work, args=(job, it), daemon=True).start()
        self.after(60, self._poll)

    def _poll(self):
        try:
            job, res = self._results.get_nowait()
        except queue.Empty:
            self.after(60, self._poll)
            return
        self._render_done(job, res)

    def _render_work(self, job, it):
        from . import effects as PE
        try:
            base, src = self.sess.base(), self.sess.sources()
            files = src.files(it.source["slot"])
            efc, anm = base.file("btlefc_sp.dat"), base.file("btlanm_sp.dat")
            if efc is None or anm is None:
                raise LookupError("the Android base has no btlefc_sp.dat / btlanm_sp.dat")
            porter = PE.EffectPorter(efc, anm)
            item, wpic = -1, None
            wit = next((i for i in reversed(self.sess.portset.items) if i.kind == "weapons" and i.enabled), None)
            if wit is not None:
                # the weapon port is in the set: the Mobile weapon layers are converted too
                from . import weapons as PW
                PW.port_weapons(porter, src.files(wit.source["slot"]), base.stems(), base.file("boot_data.dat"),
                                base.original_image)
                rec0 = PE.trace_effect(files, int(it.source["bank"]), int(it.source["entry"]),
                                       int(it.source.get("variant", -1))).record
                ents = sorted({L.entry for L in rec0.layers if L.type == 1 and L.kind == 2})
                if ents and files.get("boot_data.dat") and base.file("boot_data.dat"):
                    cands = PW.sample_items(files["boot_data.dat"], base.file("boot_data.dat"), ents[0])
                    if cands:
                        item, wpic = cands[0]
            tr = PE.trace_effect(files, int(it.source["bank"]), int(it.source["entry"]),
                                 int(it.source.get("variant", -1)), render=True, weapon=item)
            t = it.target
            bank = int(t["bank"])
            target = (bank, porter.efc.entry_count(bank)) if t.get("entry") is None else (bank, int(t["entry"]))
            o = it.options
            r = porter.port(tr, it.source["slot"], target, keep=tuple(o.get("keep") or ()),
                            keep_variants=o.get("keep_variants", "auto"), smooth=o.get("smooth", False))
            orig = PE.BaseAssets(base)
            rows = PE.preview(tr, PE.OverlayAssets(porter.files(), orig), target, len(r.conversion.kept_layers),
                              orig if t.get("entry") is not None else None, bg=(24, 24, 30), weapon=wpic)
            notes = list(r.conversion.notes)
            notes.insert(0, f"{len(r.conversion.mobile_layers)} Mobile layers, "
                            f"{len(r.conversion.kept_layers)} Android layers kept, "
                            f"{r.conversion.record.duration} ticks ({tr.length} Mobile frames), "
                            f"{len(porter.textures.images)} textures")
            res = (rows, notes, None)
        except Exception as e:
            traceback.print_exc()
            res = (None, None, str(e))
        self._results.put((job, res))           # Tk is only touched from the main thread (_poll)

    def _render_done(self, job, res):
        if job != self._job:
            return
        rows, notes, err = res
        if err:
            self.msg.configure(text=f"cannot convert: {err}")
            return
        self.rows = rows
        n = max(len(v) for v in rows.values() if v) if rows else 0
        self.scale.configure(to=max(0, n - 1))
        self.frame = min(self.frame, max(0, n - 1))
        self.msg.configure(text="\n".join(notes))
        self._show()

    TITLES = (("mobile", "Mobile — jar-exact model, 2x"),
              ("converted", "Converted — Android effect model (kept Android layers hidden)"),
              ("android", "Android original — Android effect model"))

    def _show(self):
        from PIL import Image
        from ..gui_stub import ImageTk
        z = 0.5 if self.zoom_var.get() == "50%" else 1.0
        self.view.delete("all")
        self._photos = []
        y = 4
        w = 0
        for key, title in self.TITLES:
            self.view.create_text(6, y, text=title, anchor="nw", fill="#ccc")
            y += 18
            frames = self.rows.get(key) or []
            if frames:
                im = frames[min(self.frame, len(frames) - 1)]
                if z != 1.0:
                    im = im.resize((int(im.width * z), int(im.height * z)), Image.NEAREST)
                ph = ImageTk.PhotoImage(im)
                self._photos.append(ph)
                self.view.create_image(4, y, anchor="nw", image=ph)
                w = max(w, im.width)
                y += im.height + 8
            else:
                self.view.create_text(10, y, anchor="nw", fill="#888",
                                      text="no Android record with this id" if key == "android" else "—")
                y += 28
        self.view.configure(scrollregion=(0, 0, w + 8, y))
        n = max((len(v) for v in self.rows.values() if v), default=0)
        self.frame_lbl.configure(text=f"Mobile frame {self.frame} / {max(0, n - 1)}  (tick {2 * self.frame})")

    def _on_scale(self, val):
        try:
            f = int(float(val))
        except ValueError:
            return
        if f != self.frame:
            self.frame = f
            self._show()

    def _step(self, d):
        n = max((len(v) for v in self.rows.values() if v), default=0)
        if n:
            self.frame = (self.frame + d) % n
            self.scale.set(self.frame)
            self._show()

    def _toggle_play(self):
        self.playing = not self.playing
        self.play_btn.configure(text="❚❚" if self.playing else "▶")
        if self.playing:
            self._tick()

    def _tick(self):
        if not self.playing:
            return
        self._step(1)
        self.after(66, self._tick)          # 15 fps, the Mobile frame rate

    # ------------------------------------------------------------------ the set
    def _add(self):
        if self.current is None:
            return
        it = self._collect()
        it.id = PortItem("effect", {}).id
        self.sess.portset.items.append(it)
        self.sess.changed()
        self.editing = it.id
        self.update_btn.configure(state="normal")

    def _update(self):
        old = self.sess.portset.find(self.editing) if self.editing else None
        if old is None:
            return
        it = self._collect()
        it.id, it.enabled = old.id, old.enabled
        self.sess.portset.items[self.sess.portset.items.index(old)] = it
        self.sess.changed()

    def _add_many(self, bank_only: bool):
        """Every Android record (of the current bank) that a Mobile record of this source pairs
        with: the same id, or the Mobile record + palette the same spell plays
        (:func:`ffd.ports.effects.effect_pairs`)."""
        from . import effects as PE
        slot = self.slot_var.get()
        if not slot:
            return
        cur_bank = self.current.source.get("bank") if self.current is not None else None
        if bank_only and cur_bank is None:
            messagebox.showinfo("Effect Ports", "select an effect of the bank first")
            return
        files = self.sess.sources().files(slot)
        base = self.sess.base()
        arc = self._android_archive()
        if arc is None:
            messagebox.showerror("Effect Ports", "the Android base has no btlefc_sp.dat")
            return
        pairs = {}
        if files.get("boot_data.dat") and base.file("boot_data.dat"):
            try:
                pairs = PE.effect_pairs(files["boot_data.dat"], base.file("boot_data.dat"))
            except Exception:
                pairs = {}
        mobile = {(b, e) for b, e, _nv in self.sess.sources().effects(slot)}
        opts = {"keep": [k for k, _t in KEEP if self.v[k].get()], "keep_variants": self._kv(),
                "smooth": bool(self.v["smooth"].get())}
        have = {(i.target.get("bank"), i.target.get("entry")) for i in self.sess.portset.items if i.kind == "effect"}
        n = split = 0
        for b in range(arc.bank_count()):
            if bank_only and b != cur_bank:
                continue
            for e in range(arc.entry_count(b)):
                if (b, e) in have:
                    continue
                mb, me, mv = PE.mobile_source_for(pairs, b, e)
                if (mb, me) not in mobile:
                    continue
                self.sess.portset.items.append(PortItem("effect", {"slot": slot, "bank": mb, "entry": me, "variant": mv},
                                                        {"bank": b, "entry": e, "mode": "replace"}, dict(opts)))
                n += 1
                split += (mb, me) != (b, e)
        self.sess.changed()
        self.msg.configure(text=f"added {n} effects ({split} paired through the spells that play them; "
                                f"targets already in the set were skipped)")

    def _refresh_items(self):
        if not hasattr(self, "items"):
            return
        self.items.delete(*self.items.get_children())
        for it in self.sess.portset.items:
            if it.kind == "effect":
                self.items.insert("", "end", iid=it.id, values=(("" if it.enabled else "(off) ") + it.label(),))

    def _edit(self):
        sel = [self.sess.portset.find(i) for i in self.items.selection()]
        sel = [x for x in sel if x is not None]
        if not sel:
            return
        it = sel[0]
        self.editing = it.id
        self.update_btn.configure(state="normal")
        if it.source.get("slot") in (self.slot_cb.cget("values") or ()):
            self.slot_var.set(it.source["slot"])
        self._load(it)

    def _remove(self):
        for iid in self.items.selection():
            it = self.sess.portset.find(iid)
            if it is not None:
                self.sess.portset.items.remove(it)
        self.sess.changed()
