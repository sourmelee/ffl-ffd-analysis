"""Party Ports — the Ports view for the party's job sheets in battle (:mod:`ffd.sprites.battle_spec`).

Every job sheet ``fldchr{job}_{palette}`` gets the Mobile sheet that draws the same party
member in that job (the women use the job's second Mobile sheet), through the derived spec
``character_battle.json``: each Android sprite rectangle of the battle record shows the pose
Mobile shows in the same animation slot.  The ``_1`` menu sheets come along
(``character_battle_menu.json``).

* **Left:** the Mobile chapter, the job sheets (job → party member), *Add* / *Add every job* /
  *Remove*; the menu-sheet option.
* **Centre:** *Poses* — every animation key: Mobile (jar drawing, 2x), the converted sheet and
  the Android original, both drawn by FFOracle's Android animation model (orange: keys where
  the converted pose differs from Mobile); *Sheets* — converted and original sheets;
  *Spec* — what the derivation found, and *Write specs* to regenerate the two JSON files from
  the loaded data.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import traceback

from ..gui_stub import tk, ttk, messagebox
from ..gui_core.base import TabBase
from .model import PortItem, target_stem
from .session import get_session


def _mappings_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sprites", "mappings")


class PartyPortTab(TabBase):
    LABEL = "Party Ports"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._mark_set)
        self._job = 0
        self._results = queue.Queue()
        self._ports = []               # JobPort list
        self._images = {}
        self._photos = []
        self._build()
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
        self.slot_cb.bind("<<ComboboxSelected>>", lambda _e: self._reload())
        ttk.Label(left, text="Job sheets (Android file ← Mobile sheet, palette)",
                  font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w", pady=(8, 0)); r += 1
        self.tree = ttk.Treeview(left, columns=("src", "set"), show="tree headings", selectmode="extended",
                                 height=18)
        self.tree.heading("#0", text="Android")
        self.tree.heading("src", text="Mobile chpk")
        self.tree.heading("set", text="in set")
        self.tree.column("#0", width=150)
        self.tree.column("src", width=80)
        self.tree.column("set", width=44, anchor="center")
        self.tree.grid(row=r, column=0, sticky="nsew"); r += 1
        left.grid_rowconfigure(r - 1, weight=1)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.menu_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(left, text="also the _1 menu sheets", variable=self.menu_var).grid(
            row=r, column=0, sticky="w", pady=(4, 0)); r += 1
        bar = ttk.Frame(left)
        bar.grid(row=r, column=0, sticky="ew", pady=4); r += 1
        ttk.Button(bar, text="Add selected", command=self._add_selected).pack(side="left", padx=1)
        ttk.Button(bar, text="Add every job", command=self._add_all).pack(side="left", padx=1)
        ttk.Button(bar, text="Remove", command=self._remove_selected).pack(side="left", padx=1)
        self.msg = ttk.Label(left, text="", wraplength=280, justify="left", foreground="#555")
        self.msg.grid(row=r, column=0, sticky="w"); r += 1
        left.grid_columnconfigure(0, weight=1)

        mid = ttk.Frame(hp)
        hp.add(mid, weight=4)
        self.nb = ttk.Notebook(mid)
        self.nb.pack(fill="both", expand=True)
        poses = ttk.Frame(self.nb)
        self.nb.add(poses, text="Poses")
        zbar = ttk.Frame(poses)
        zbar.pack(side="bottom", fill="x")
        ttk.Label(zbar, text="zoom").pack(side="left", padx=4)
        self.zoom_var = tk.StringVar(value="100%")
        zc = ttk.Combobox(zbar, textvariable=self.zoom_var, values=("100%", "200%"), state="readonly", width=6)
        zc.pack(side="left")
        zc.bind("<<ComboboxSelected>>", lambda _e: self._show())
        body = ttk.Frame(poses)
        body.pack(fill="both", expand=True)
        self.pose_view = self._scroll_canvas(body)
        sheets = ttk.Frame(self.nb)
        self.nb.add(sheets, text="Sheets")
        self.sheet_view = self._scroll_canvas(sheets)
        spec = ttk.Frame(self.nb)
        self.nb.add(spec, text="Spec")
        sbar = ttk.Frame(spec)
        sbar.pack(side="bottom", fill="x", pady=2)
        ttk.Button(sbar, text="Derive", command=self._derive).pack(side="left", padx=2)
        ttk.Button(sbar, text="Write specs", command=self._write_specs).pack(side="left", padx=2)
        self.spec_text = tk.Text(spec, wrap="word", height=20)
        self.spec_text.pack(fill="both", expand=True)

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

    def _reload(self):
        from ..sprites import battle_spec as BS
        try:
            src, base = self.sess.sources(), self.sess.base()
        except Exception as e:
            self.msg.configure(text=f"sources: {e}")
            return
        slots = [s for s in src.labels()
                 if all(n in src.files(s) for n in ("chpk.dat", "btlanm.dat", "boot_data.dat"))]
        self.slot_cb.configure(values=slots)
        if self.slot_var.get() not in slots:
            self.slot_var.set(next((s for s in slots if "gladiator" in s.lower()), (slots or [""])[-1]))
        self.tree.delete(*self.tree.get_children())
        self._ports = []
        slot = self.slot_var.get()
        ab, cs = base.file("boot_data.dat"), base.file("chara_set.dat")
        if not slot or ab is None or cs is None:
            self.msg.configure(text="needs a Mobile chapter (chpk, btlanm, boot_data) and the Android "
                                    "boot_data.dat / chara_set.dat")
            return
        files = src.files(slot)
        try:
            stems = base.stems() or None
            self._ports = BS.job_ports(files["boot_data.dat"], ab, BS.palette_members(cs), stems)
        except Exception as e:
            traceback.print_exc()
            self.msg.configure(text=f"job tables: {e}")
            return
        from ..mobile.images import entry_count
        n = entry_count(files["chpk.dat"])
        jobs = {}
        for i, jp in enumerate(self._ports):
            if jp.job not in jobs:
                jobs[jp.job] = self.tree.insert("", "end", iid=f"j{jp.job}", open=False,
                                                text=f"{jp.job} {jp.name} — fldchr{jp.android_model}")
            ok = jp.mobile_model < n
            self.tree.insert(jobs[jp.job], "end", iid=f"p{i}",
                             text=f"{jp.stem}  {jp.character}",
                             values=(f"{jp.mobile_model} #{jp.palette}" if ok else f"{jp.mobile_model}: none",))
        self._mark_set()
        self.msg.configure(text=f"{len(self._ports)} job sheets; the women's files take the job's second "
                                "Mobile sheet.")

    def _items_by_stem(self):
        out = {}
        for it in self.sess.portset.items:
            if it.kind == "character":
                st = target_stem(it)
                if st:
                    out[st] = it
        return out

    def _mark_set(self):
        if not hasattr(self, "tree"):
            return
        have = self._items_by_stem()
        for i, jp in enumerate(self._ports):
            iid = f"p{i}"
            if self.tree.exists(iid):
                self.tree.set(iid, "set", "✓" if jp.stem in have else "")

    def _selected_ports(self):
        out = []
        for iid in self.tree.selection():
            if iid.startswith("p"):
                out.append(self._ports[int(iid[1:])])
            else:
                out += [p for p in self._ports if f"j{p.job}" == iid]
        seen, uniq = set(), []
        for p in out:
            if p.stem not in seen:
                seen.add(p.stem)
                uniq.append(p)
        return uniq

    def _item_for(self, jp) -> PortItem:
        return PortItem("character", {"slot": self.slot_var.get(), "pack": "chpk.dat", "entry": jp.mobile_model,
                                      "palette": jp.palette},
                        {"mode": "replace", "id": jp.android_model, "variant": jp.palette},
                        {"spec": "auto", "menu_sheet": bool(self.menu_var.get())},
                        note=f"{jp.name} / {jp.character}")

    def _add(self, ports):
        have = self._items_by_stem()
        n = 0
        for jp in ports:
            new = self._item_for(jp)
            old = have.get(jp.stem)
            if old is not None:
                new.id, new.enabled = old.id, old.enabled
                self.sess.portset.items[self.sess.portset.items.index(old)] = new
            else:
                self.sess.portset.items.append(new)
            n += 1
        if n:
            self.sess.changed()
            self.msg.configure(text=f"{n} job sheet(s) in the set")

    def _add_selected(self):
        self._add(self._selected_ports())

    def _add_all(self):
        self._add(list(self._ports))

    def _remove_selected(self):
        have = self._items_by_stem()
        gone = [have[p.stem] for p in self._selected_ports() if p.stem in have]
        for it in gone:
            self.sess.portset.items.remove(it)
        if gone:
            self.sess.changed()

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
        if kind == "pose":
            self._images, notes = val
            self.msg.configure(text="\n".join(notes))
            self._show()
        elif kind == "derive":
            self.spec_text.delete("1.0", "end")
            self.spec_text.insert("end", val)
            self.msg.configure(text="derived")

    def _on_select(self):
        sel = [i for i in self.tree.selection() if i.startswith("p")]
        if not sel:
            return
        jp = self._ports[int(sel[0][1:])]
        it = self._item_for(jp)
        slot = self.slot_var.get()

        def fn():
            from ..sprites import battle_spec as BS
            from .convert import convert_item
            base, src = self.sess.base(), self.sess.sources()
            files = src.files(slot)
            c = convert_item(it, src, base, self.sess.ctx(), stem=jp.stem, encode_files=False)
            mob = BS.mobile_record(files["btlanm.dat"], BS.JOB_RECORD)
            rec = BS.android_record(base.file("btlanm_sp.dat"), BS.JOB_RECORD)
            orig = base.original_image(jp.stem)
            ms = c.source_image
            diff = BS.compare(mob, rec, ms, c.image)
            marks = {(a, k) for a, k, d in diff if d}
            rows = [("converted", c.image)] + ([("Android", orig)] if orig is not None else [])
            strip = BS.pose_strip(mob, rec, ms, rows, size=(64, 64), marks=marks)
            menus = [(x.stem, x.image, base.original_image(x.stem)) for x in c.extra]
            notes = [f"{jp.stem} ← chpk {jp.mobile_model} palette {jp.palette} ({jp.character}, "
                     f"{'second' if jp.variant else 'first'} job sheet)",
                     f"{len(diff) - len(marks)} / {len(diff)} keys pose exactly like Mobile"
                     + (f"; differing: {', '.join(f'{a}.{k}' for a, k in sorted(marks))}" if marks else "")]
            return {"strip": strip, "sheet": c.image, "orig": orig, "menus": menus}, notes + list(c.notes)
        self._start("pose", fn)

    def _derive(self):
        slot = self.slot_var.get()

        def fn():
            from ..sprites import battle_spec as BS
            base, src = self.sess.base(), self.sess.sources()
            files = src.files(slot)
            b, m, ders = BS.default_specs(files["btlanm.dat"], base.file("btlanm_sp.dat"))
            lines = []
            for d in ders:
                lines.append(f"Mobile btlanm 0:{d.mobile_entry} -> Android btlanm_sp 0:{d.android_entry}")
                for s, ch in sorted(d.choices.items()):
                    u, v, w, h = ch.rect
                    if ch.source is None:
                        lines.append(f"  sprite {s:2d} ({u},{v} {w}x{h}): {ch.why}")
                        continue
                    x, y = ch.source.rect[:2]
                    lines.append(f"  sprite {s:2d} ({u},{v} {w}x{h}) <- Mobile ({x},{y}) at {ch.source.x},"
                                 f"{ch.source.y}" + (f" transform {ch.source.transform}" if ch.source.transform else "")
                                 + f"  anims {sorted({sl.anim for sl in ch.slots})}  [{ch.why}]")
                for n in d.notes:
                    lines.append(f"  ! {n}")
                for n in d.unpaired:
                    lines.append(f"  - {n}")
                lines.append("")
            return "\n".join(lines)
        self._start("derive", fn)

    def _write_specs(self):
        slot = self.slot_var.get()
        if not slot:
            return
        from ..sprites import battle_spec as BS
        d = _mappings_dir()
        if not messagebox.askyesno("Write specs", f"Regenerate {BS.JOB_SPEC} and {BS.MENU_SPEC} in\n{d}\n"
                                                  "from the loaded Mobile and Android data?"):
            return
        try:
            base, src = self.sess.base(), self.sess.sources()
            files = src.files(slot)
            paths = [os.path.join(d, BS.JOB_SPEC), os.path.join(d, BS.MENU_SPEC)]
            olds = []
            for pth in paths:
                try:
                    with open(pth, encoding="utf-8") as f:
                        olds.append(json.load(f))
                except (OSError, ValueError):
                    olds.append(None)
            b, m, _d = BS.default_specs(files["btlanm.dat"], base.file("btlanm_sp.dat"), olds[0], olds[1])
            for pth, sp in zip(paths, (b, m)):
                with open(pth, "w", encoding="utf-8") as f:
                    json.dump(sp, f, indent=2, ensure_ascii=False)
                    f.write("\n")
            self.msg.configure(text="wrote " + ", ".join(os.path.basename(p) for p in paths))
        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("Write specs", str(e))

    # ------------------------------------------------------------------ drawing
    def _show(self):
        from PIL import Image
        from ..gui_stub import ImageTk
        self._photos = []
        k = 2 if self.zoom_var.get() == "200%" else 1
        self.pose_view.delete("all")
        strip = self._images.get("strip")
        if strip is not None:
            im = strip.resize((strip.width * k, strip.height * k), Image.NEAREST) if k > 1 else strip
            ph = ImageTk.PhotoImage(im)
            self._photos.append(ph)
            self.pose_view.create_image(0, 0, anchor="nw", image=ph)
            self.pose_view.configure(scrollregion=(0, 0, im.width, im.height))
        self.sheet_view.delete("all")
        rows = [[("converted", self._images.get("sheet")), ("Android original", self._images.get("orig"))]]
        for stem, conv, orig in self._images.get("menus") or []:
            rows.append([(f"{stem} (menus) converted", conv), (f"{stem} original", orig)])
        y, wmax = 4, 0
        for row in rows:
            x, hmax = 4, 0
            for title, im in row:
                self.sheet_view.create_text(x, y, text=title, anchor="nw", fill="#ccc")
                if im is None:
                    self.sheet_view.create_text(x, y + 18, text="—", anchor="nw", fill="#888")
                    x += 160
                    continue
                bg = Image.new("RGBA", im.size, (64, 64, 96, 255))
                bg.alpha_composite(im.convert("RGBA"))
                ph = ImageTk.PhotoImage(bg)
                self._photos.append(ph)
                self.sheet_view.create_image(x, y + 16, anchor="nw", image=ph)
                hmax = max(hmax, bg.height + 20)
                x += bg.width + 12
            wmax = max(wmax, x)
            y += max(hmax, 40) + 8
        self.sheet_view.configure(scrollregion=(0, 0, wmax, y))
