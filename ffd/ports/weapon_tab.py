"""Weapon Ports — the Ports view for weapon art (:mod:`ffd.ports.weapons`).

One item ports every weapon at once: the weapon pictures (``efcimg0_*``), the swing
animations (``btlanm_sp`` bank 2) and, optionally, every effect with a weapon layer.

* **Left:** the Mobile source, the options, *Add to set* / *Update item*; the Android effects
  with a weapon layer (the swings) and the items to preview them with.
* **Centre:** *Pictures* — every ported picture under its Android original (a gold line marks
  the pictures made for Android-only items); *Swing* — the selected swing, frame by frame:
  Mobile (jar-exact model, 2x), converted and Android original (FFOracle's Android effect
  model), the character holding the chosen item.
"""

from __future__ import annotations

import queue
import threading
import traceback

from ..gui_stub import tk, ttk
from ..gui_core.base import TabBase
from .model import PortItem, effective_options
from .session import get_session


class WeaponPortTab(TabBase):
    LABEL = "Weapon Ports"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._refresh_item)
        self.rows = {}
        self.frame = 0
        self.playing = False
        self._job = 0
        self._results = queue.Queue()
        self._sheet = None
        self._items = []              # (item id, Android picture) for the selected swing
        self._build()
        self._refresh_item()
        self.after_idle(self._reload)

    # ------------------------------------------------------------------ layout
    def _build(self):
        hp = ttk.Panedwindow(self, orient="horizontal")
        hp.pack(fill="both", expand=True, padx=6, pady=6)
        left = ttk.Frame(hp)
        hp.add(left, weight=1)
        r = 0
        ttk.Label(left, text="Mobile source", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w")
        r += 1
        self.slot_var = tk.StringVar()
        self.slot_cb = ttk.Combobox(left, textvariable=self.slot_var, state="readonly", width=24)
        self.slot_cb.grid(row=r, column=0, sticky="ew"); r += 1
        ttk.Label(left, text="Gladiator Hall's item table is the one the Android items follow.",
                  wraplength=260, foreground="#555").grid(row=r, column=0, sticky="w"); r += 1
        self.animations_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(left, text="convert the weapon animations", variable=self.animations_var,
                        command=self._update_swing_control).grid(row=r, column=0, sticky="w", pady=(6, 0))
        r += 1
        self.swings_var = tk.BooleanVar(value=True)
        self.swings_cb = ttk.Checkbutton(left, text="also convert the swing effects", variable=self.swings_var)
        self.swings_cb.grid(row=r, column=0, sticky="w")
        r += 1
        ttk.Label(left, text="Turn both off to port the weapon pictures with the original Android animations.",
                  wraplength=260, foreground="#555").grid(row=r, column=0, sticky="w"); r += 1
        bar = ttk.Frame(left)
        bar.grid(row=r, column=0, sticky="ew", pady=6); r += 1
        ttk.Button(bar, text="Preview pictures", command=self._render_sheet).pack(side="left", padx=1)
        self.add_btn = ttk.Button(bar, text="Add to set", command=self._add)
        self.add_btn.pack(side="left", padx=1)
        self.remove_btn = ttk.Button(bar, text="Remove", command=self._remove)
        self.remove_btn.pack(side="left", padx=1)
        self.item_lbl = ttk.Label(left, text="", wraplength=260)
        self.item_lbl.grid(row=r, column=0, sticky="w"); r += 1
        ttk.Label(left, text="Swing effects (Android, weapon layer)", font=("TkDefaultFont", 9, "bold")).grid(
            row=r, column=0, sticky="w", pady=(8, 0)); r += 1
        self.tree = ttk.Treeview(left, columns=("src",), show="tree headings", selectmode="browse", height=14)
        self.tree.heading("#0", text="btlefc_sp")
        self.tree.heading("src", text="Mobile source")
        self.tree.column("#0", width=90)
        self.tree.column("src", width=120)
        self.tree.grid(row=r, column=0, sticky="nsew"); r += 1
        left.grid_rowconfigure(r - 1, weight=1)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_swing())
        ttk.Label(left, text="held item").grid(row=r, column=0, sticky="w"); r += 1
        self.item_var = tk.StringVar()
        self.item_cb = ttk.Combobox(left, textvariable=self.item_var, state="readonly", width=30)
        self.item_cb.grid(row=r, column=0, sticky="ew"); r += 1
        self.item_cb.bind("<<ComboboxSelected>>", lambda _e: self._render_swing())
        self.msg = ttk.Label(left, text="", wraplength=260, justify="left", foreground="#555")
        self.msg.grid(row=r, column=0, sticky="w"); r += 1
        left.grid_columnconfigure(0, weight=1)

        mid = ttk.Frame(hp)
        hp.add(mid, weight=4)
        self.nb = ttk.Notebook(mid)
        self.nb.pack(fill="both", expand=True)
        pics = ttk.Frame(self.nb)
        self.nb.add(pics, text="Pictures")
        self.sheet_view = self._scroll_canvas(pics)
        swing = ttk.Frame(self.nb)
        self.nb.add(swing, text="Swing")
        bar = ttk.Frame(swing)
        bar.pack(side="bottom", fill="x", pady=2)
        self.play_btn = ttk.Button(bar, text="▶", width=3, command=self._toggle_play)
        self.play_btn.pack(side="left")
        ttk.Button(bar, text="◀", width=3, command=lambda: self._step(-1)).pack(side="left")
        ttk.Button(bar, text="▶|", width=3, command=lambda: self._step(1)).pack(side="left")
        self.scale = ttk.Scale(bar, from_=0, to=1, orient="horizontal", command=self._on_scale)
        self.scale.pack(side="left", fill="x", expand=True, padx=6)
        self.frame_lbl = ttk.Label(bar, text="", width=24)
        self.frame_lbl.pack(side="left")
        self.zoom_var = tk.StringVar(value="50%")
        zc = ttk.Combobox(bar, textvariable=self.zoom_var, values=("50%", "100%"), state="readonly", width=6)
        zc.pack(side="left", padx=4)
        zc.bind("<<ComboboxSelected>>", lambda _e: self._show())
        body = ttk.Frame(swing)
        body.pack(fill="both", expand=True)
        self.view = self._scroll_canvas(body)
        self._photos = []
        self._sheet_photo = None

    @staticmethod
    def _scroll_canvas(parent):
        c = tk.Canvas(parent, bg="#202024", highlightthickness=0)
        vs = ttk.Scrollbar(parent, orient="vertical", command=c.yview)
        hs = ttk.Scrollbar(parent, orient="horizontal", command=c.xview)
        c.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        c.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        return c

    # ------------------------------------------------------------------ data
    def on_data_change(self):
        if hasattr(self, "tree"):
            self.after_idle(self._reload)

    def _item(self):
        return next((i for i in reversed(self.sess.portset.items) if i.kind == "weapons"), None)

    def _reload(self):
        try:
            src = self.sess.sources()
        except Exception as e:
            self.msg.configure(text=f"sources: {e}")
            return
        slots = [s for s in src.labels() if "btlanm.dat" in src.files(s) and "bip.dat" in src.files(s)]
        self.slot_cb.configure(values=slots)
        it = self._item()
        if it is not None and it.source.get("slot") in slots:
            self.slot_var.set(it.source["slot"])
        elif self.slot_var.get() not in slots:
            self.slot_var.set(next((s for s in slots if "gladiator" in s.lower()), (slots or [""])[-1]))
        self.tree.delete(*self.tree.get_children())
        base = self.sess.base()
        efc = base.file("btlefc_sp.dat")
        if efc is None:
            self.msg.configure(text="the Android base has no btlefc_sp.dat")
            return
        from . import weapons as PW, effects as PE
        slot = self.slot_var.get()
        files = src.files(slot) if slot else {}
        pairs = {}
        if files.get("boot_data.dat") and base.file("boot_data.dat"):
            try:
                pairs = PE.effect_pairs(files["boot_data.dat"], base.file("boot_data.dat"))
            except Exception:
                pairs = {}
        for b, e in PW.swing_targets(efc):
            mb, me, mv = PE.mobile_source_for(pairs, b, e)
            self.tree.insert("", "end", iid=f"{b}:{e}", text=f"{b}:{e}",
                             values=(f"{mb}:{me}" + (f" v{mv}" if mv >= 0 else ""),))
        if not slots:
            self.msg.configure(text="no Mobile chapter with bip.dat and btlanm.dat is loaded")

    def _refresh_item(self):
        if not hasattr(self, "item_lbl"):
            return
        it = self._item()
        if it is None:
            self.item_lbl.configure(text="not in the port set")
            self.add_btn.configure(text="Add to set")
        else:
            self.item_lbl.configure(text=("" if it.enabled else "(off) ") + it.label())
            self.add_btn.configure(text="Update item")
            options = effective_options(it)
            self.animations_var.set(options["animations"])
            self.swings_var.set(options["swings"])
        self._update_swing_control()

    def _update_swing_control(self):
        self.swings_cb.configure(state="normal" if self.animations_var.get() else "disabled")

    def _collect(self) -> PortItem:
        return PortItem("weapons", {"slot": self.slot_var.get()}, {"mode": "replace"},
                        {"animations": self.animations_var.get(), "swings": self.swings_var.get()})

    def _add(self):
        if not self.slot_var.get():
            return
        new = self._collect()
        old = self._item()
        if old is not None:
            new.id, new.enabled = old.id, old.enabled
            self.sess.portset.items[self.sess.portset.items.index(old)] = new
        else:
            self.sess.portset.items.append(new)
        self.sess.changed()

    def _remove(self):
        it = self._item()
        if it is not None:
            self.sess.portset.items.remove(it)
            self.sess.changed()

    # ------------------------------------------------------------------ swings
    def _target(self):
        sel = self.tree.selection()
        if not sel:
            return None
        b, e = sel[0].split(":")
        return int(b), int(e)

    def _on_swing(self):
        tgt = self._target()
        if tgt is None:
            return
        from . import weapons as PW
        from ..items.parser import parse_items_android
        self._items = []
        try:
            base, src = self.sess.base(), self.sess.sources()
            files = src.files(self.slot_var.get())
            efc = base.file("btlefc_sp.dat")
            from ..effects.archive import Archive, EfcRecord
            arc = Archive(efc)
            buf, off = arc.record(*tgt)
            rec = EfcRecord.parse(buf, off)
            entries = sorted({L[3] for L in rec.layers if L[0] == 0 and L[1] in (2, 3) and L[2] == 2})
            ab = base.file("boot_data.dat")
            if entries and files.get("boot_data.dat") and ab:
                names = parse_items_android(ab)
                for i, pic in PW.sample_items(files["boot_data.dat"], ab, entries[0]):
                    nm = (names[i] or {}).get("name", "") if i < len(names) else ""
                    self._items.append((i, pic, f"{i} {nm} (efcimg0_{pic[0]}_{pic[1]})"))
        except Exception as e:
            self.msg.configure(text=f"items: {e}")
        self.item_cb.configure(values=[x[2] for x in self._items])
        self.item_var.set(self._items[0][2] if self._items else "")
        self._render_swing()

    # ------------------------------------------------------------------ work
    def _start(self, kind, fn):
        self._job += 1
        job = self._job
        self.msg.configure(text="rendering…")

        def work():
            try:
                res = (kind, fn(), None)
            except Exception as e:
                traceback.print_exc()
                res = (kind, None, str(e))
            self._results.put((job, res))      # Tk is only touched from the main thread (_poll)

        threading.Thread(target=work, daemon=True).start()
        self.after(60, self._poll)

    def _poll(self):
        try:
            job, res = self._results.get_nowait()
        except queue.Empty:
            self.after(60, self._poll)
            return
        if job != self._job:
            return
        kind, val, err = res
        if err:
            self.msg.configure(text=f"cannot convert: {err}")
            return
        if kind == "sheet":
            self._sheet, notes = val
            self.msg.configure(text="\n".join(notes[:12]) + ("\n…" if len(notes) > 12 else ""))
            self._show_sheet()
            self.nb.select(0)
        else:
            self.rows, notes = val
            n = max((len(v) for v in self.rows.values() if v), default=0)
            self.scale.configure(to=max(0, n - 1))
            self.frame = min(self.frame, max(0, n - 1))
            self.msg.configure(text="\n".join(notes))
            self._show()
            self.nb.select(1)

    def _porter(self, slot: str, *, animations=True):
        """(base, Mobile files, porter with the weapons ported, WeaponPortResult); runs in the
        worker thread, so the slot is read on the main thread and passed in."""
        from . import effects as PE, weapons as PW
        base, src = self.sess.base(), self.sess.sources()
        efc, anm = base.file("btlefc_sp.dat"), base.file("btlanm_sp.dat")
        if efc is None or anm is None:
            raise LookupError("the Android base has no btlefc_sp.dat / btlanm_sp.dat")
        files = src.files(slot)
        porter = PE.EffectPorter(efc, anm)
        res = PW.port_weapons(porter, files, base.stems(), base.file("boot_data.dat"), base.original_image,
                              animations=animations)
        return base, files, porter, res

    def _render_sheet(self):
        slot = self.slot_var.get()
        if not slot:
            return

        def fn():
            from . import weapons as PW
            base, _files, _porter, res = self._porter(slot, animations=False)
            return PW.texture_sheet(res, base.original_image), [
                f"{len(res.textures)} pictures, swing animations {sorted(res.layouts)}"] + res.notes
        self._start("sheet", fn)

    def _render_swing(self):
        tgt = self._target()
        slot = self.slot_var.get()
        if tgt is None or not slot:
            return
        pick = next((x for x in self._items if x[2] == self.item_var.get()), None)

        def fn():
            from . import effects as PE, weapons as PW
            base, files, porter, _res = self._porter(slot)
            pairs = {}
            if files.get("boot_data.dat") and base.file("boot_data.dat"):
                pairs = PE.effect_pairs(files["boot_data.dat"], base.file("boot_data.dat"))
            mb, me, mv = PE.mobile_source_for(pairs, *tgt)
            tr = PE.trace_effect(files, mb, me, mv)
            r = porter.port(tr, slot, tgt, keep=("events", "actors"))
            conv = PE.OverlayAssets(porter.files(), PE.BaseAssets(base))
            rows = PW.swing_preview(files, base, r, conv, item=pick[0] if pick else None, frames_max=10 ** 6)
            notes = [f"Mobile {mb}:{me} -> btlefc_sp {tgt[0]}:{tgt[1]}"
                     + (f", holding item {pick[0]}" if pick else ", no item swings with it on both platforms")]
            return rows, notes + list(r.conversion.notes)
        self._start("swing", fn)

    # ------------------------------------------------------------------ drawing
    def _show_sheet(self):
        from ..gui_stub import ImageTk
        self.sheet_view.delete("all")
        if self._sheet is None:
            return
        self._sheet_photo = ImageTk.PhotoImage(self._sheet)
        self.sheet_view.create_image(0, 0, anchor="nw", image=self._sheet_photo)
        self.sheet_view.configure(scrollregion=(0, 0, self._sheet.width, self._sheet.height))

    TITLES = (("mobile", "Mobile — jar-exact model, 2x"),
              ("converted", "Converted — Android effect model (kept Android layers hidden)"),
              ("android", "Android original — Android effect model"))

    def _show(self):
        from PIL import Image
        from ..gui_stub import ImageTk
        self.view.delete("all")
        self._photos = []
        y, w = 4, 0
        for key, title in self.TITLES:
            self.view.create_text(6, y, text=title, anchor="nw", fill="#ccc")
            y += 18
            frames = self.rows.get(key) or []
            if frames:
                im = frames[min(self.frame, len(frames) - 1)]
                if self.zoom_var.get() == "50%":
                    im = im.resize((im.width // 2, im.height // 2), Image.NEAREST)
                ph = ImageTk.PhotoImage(im)
                self._photos.append(ph)
                self.view.create_image(4, y, anchor="nw", image=ph)
                w = max(w, im.width)
                y += im.height + 8
            else:
                self.view.create_text(10, y, anchor="nw", fill="#888", text="—")
                y += 28
        self.view.configure(scrollregion=(0, 0, w + 8, y))
        n = max((len(v) for v in self.rows.values() if v), default=0)
        self.frame_lbl.configure(text=f"Mobile frame {self.frame} / {max(0, n - 1)}")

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
