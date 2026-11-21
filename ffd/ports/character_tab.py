"""Experimental Mobile character conversion and editable palette transfer."""
from __future__ import annotations
import copy
import re
from pathlib import Path

from ..gui_stub import tk, ttk, filedialog, messagebox, ImageTk
from ..gui_core.base import TabBase
from ..constants import CHARA_TABLE
from ..mobile.images import entry_image
from .character_recolor import (indexed_sheet, palette_rows, suggest_mapping, apply_mapping,
                                sheet_fingerprint)
from .model import PortItem, PortSet, load_portset, save_portset
from .session import get_session


class CharacterRecolorTab(TabBase):
    LABEL = "Character Lab (experimental)"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.catalog, self.mapping, self._photos = {}, {}, []
        self.source_image = None
        self._build()
        self.after_idle(self._reload)

    def _build(self):
        controls = ttk.Frame(self)
        controls.pack(fill="x", padx=8, pady=6)
        self.mode = tk.StringVar(value="Field")
        cb = ttk.Combobox(controls, textvariable=self.mode, values=("Field", "Battle"), state="readonly", width=10)
        cb.grid(row=0, column=0, sticky="w")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._reload())
        ttk.Button(controls, text="Reload sources", command=self._reload).grid(row=0, column=1)
        ttk.Label(controls, text="Mobile shape + donor colors; inferred recolors, not recovered originals.").grid(row=0, column=2, sticky="w", padx=8)
        self.source = tk.StringVar()
        self.donor = tk.StringVar()
        self.target = tk.StringVar()
        self.source_cb = self._combo(controls, "Mobile source sheet / palette", self.source, 1, self._source_changed)
        self.donor_cb = self._combo(controls, "Donor sheet / palette", self.donor, 2, self._donor_changed)
        self.target_cb = self._combo(controls, "Output Android / FFSeraph stem", self.target, 3, self._preview)
        self.target_cb.configure(state="normal")
        self.target_cb.bind("<Return>", lambda _e: self._preview())
        self.target_cb.bind("<FocusOut>", lambda _e: self._preview())
        self.strategy = tk.StringVar(value="index")
        opts = ttk.Frame(controls)
        opts.grid(row=4, column=1, columnspan=2, sticky="w", pady=5)
        ttk.Combobox(opts, textvariable=self.strategy, values=("index", "luminance"), state="readonly", width=12).pack(side="left")
        ttk.Button(opts, text="Suggest from donor", command=self._suggest).pack(side="left", padx=4)
        ttk.Button(opts, text="Restore source colors", command=self._reset).pack(side="left")
        ttk.Label(controls, text="Filter source (e.g. Paladin Nacht)").grid(row=5, column=0, sticky="w")
        self.search = tk.StringVar()
        ttk.Entry(controls, textvariable=self.search).grid(row=5, column=1, columnspan=2, sticky="ew")
        self.search.trace_add("write", lambda *_: self._filter_sources())
        controls.columnconfigure(2, weight=1)
        pane = ttk.Panedwindow(self, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=8)
        left, right = ttk.Frame(pane), ttk.Frame(pane)
        pane.add(left, weight=1)
        pane.add(right, weight=3)
        ttk.Label(left, text="Double-click a row, then choose a donor color or enter #RRGGBB.").pack(anchor="w")
        self.rows = ttk.Treeview(left, columns=("rgb", "new", "pixels"), show="tree headings", height=15)
        for key, title, width in (("#0", "Index", 48), ("rgb", "Source", 86), ("new", "Replacement", 86), ("pixels", "Pixels", 60)):
            self.rows.heading(key, text=title)
            self.rows.column(key, width=width)
        self.rows.pack(fill="both", expand=True)
        self.rows.bind("<<TreeviewSelect>>", self._select_color)
        self.rows.bind("<Double-1>", lambda _e: self.color_entry.focus_set())
        edit = ttk.Frame(left)
        edit.pack(fill="x", pady=5)
        self.color = tk.StringVar()
        self.color_entry = ttk.Combobox(edit, textvariable=self.color, width=14)
        self.color_entry.pack(side="left")
        self.color_entry.bind("<Return>", lambda _e: self._edit())
        ttk.Button(edit, text="Apply color", command=self._edit).pack(side="left", padx=4)
        self.menu_sheet = tk.BooleanVar(value=True)
        ttk.Checkbutton(left, text="Include battle menu sheet (_1)", variable=self.menu_sheet, command=self._preview).pack(anchor="w")
        ttk.Label(left, text="Index transfer suits related palettes. Luminance transfer is a rough suggestion;\nhair, skin and clothing assignments require review.", wraplength=350).pack(anchor="w", pady=5)
        self.canvas = tk.Canvas(right, background="#282830", highlightthickness=0)
        sy = ttk.Scrollbar(right, orient="vertical", command=self.canvas.yview)
        sx = ttk.Scrollbar(right, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        buttons = ttk.Frame(self)
        buttons.pack(fill="x", padx=8, pady=6)
        for text, action in (("Add to port set", self._add), ("Export replacement folder...", self._export),
                             ("Save recipe...", self._save), ("Load recipe...", self._load)):
            ttk.Button(buttons, text=text, command=action).pack(side="left", padx=3)
        self.status = ttk.Label(self, text="Load Mobile scratchpads and an Android base in Files / Port Output.", wraplength=1100)
        self.status.pack(fill="x", padx=8, pady=(0, 6))

    def _combo(self, parent, title, var, row, action):
        ttk.Label(parent, text=title).grid(row=row, column=0, sticky="w", pady=3)
        cb = ttk.Combobox(parent, textvariable=var, state="readonly", width=90)
        cb.grid(row=row, column=1, columnspan=2, sticky="ew")
        cb.bind("<<ComboboxSelected>>", lambda _e: action())
        return cb

    def on_data_change(self):
        if hasattr(self, "status"):
            self.after_idle(self._reload)

    def _reload(self):
        try:
            src, base = self.sess.sources(), self.sess.base()
            self.catalog = {}
            names = {r[3]: r[2] for r in CHARA_TABLE}
            pals = {r[4]: r[2] for r in CHARA_TABLE[:8]}
            from ..text.system_message import parse_system_message_msd
            raw_names = base.file("system_message.dat") or base.file("system_message.msd")
            english_jobs = (parse_system_message_msd(raw_names).get("Job") or []) if raw_names else []
            for slot in src.labels():
                if "chpk.dat" not in src.files(slot):
                    continue
                jobs = {}
                from ..jobs.parser import parse_jobs_mobile
                for job in parse_jobs_mobile(src.files(slot).get("boot_data.dat", b"")):
                    if not job:
                        continue
                    body = job.get("body", b"")
                    jid = job.get("id", -1)
                    en = english_jobs[jid].get("en", "") if 0 <= jid < len(english_jobs) else ""
                    en = "Dark Knight" if en == "D. Knight" else en
                    title = f"{en} / {job.get('name', '')}" if en and en != "???" else job.get("name", "")
                    for k in (1, 3):
                        if len(body) > k and body[k]:
                            jobs.setdefault(body[k], []).append(title)
                for entry, count, _ in src.entries(slot, "chpk.dat"):
                    im = entry_image(src.pack(slot, "chpk.dat"), entry)
                    if im is None or ((im.size == (112, 48)) != (self.mode.get() == "Battle")):
                        continue
                    if self.mode.get() == "Field" and im.size not in ((80, 144), (80, 72), (64, 72), (48, 72)):
                        continue
                    label = "/".join(jobs.get(entry, [])) if self.mode.get() == "Battle" else names.get(entry, "")
                    for pal in range(count):
                        who = pals.get(pal, "") if self.mode.get() == "Battle" else ""
                        key = f"{slot} | chpk {entry} p{pal} | {label} {who}".strip()
                        self.catalog[key] = {"slot": slot, "pack": "chpk.dat", "entry": entry, "palette": pal}
            keys = list(self.catalog)
            self.source_cb.configure(values=keys)
            self._filter_sources()
            donors = keys + ["Android | " + s for s in sorted(base.stems()) if s.startswith("fldchr")]
            self.donor_cb.configure(values=donors)
            targets = sorted(s for s in base.stems() if s.startswith("fldchr") and len(s.split("_")) == 2)
            self.target_cb.configure(values=targets)
            if self.source.get() not in self.catalog:
                self.source.set(next((k for k,v in self.catalog.items() if v["entry"] == (13 if self.mode.get() == "Field" else 30) and v["palette"] == 0), keys[0] if keys else ""))
            if self.donor.get() not in donors:
                self.donor.set(next((k for k,v in self.catalog.items() if v["entry"] == (17 if self.mode.get() == "Field" else 30) and v["palette"] == (0 if self.mode.get() == "Field" else 4)), self.source.get()))
            self._source_changed()
        except Exception as exc:
            self.status.configure(text=str(exc))

    def _filter_sources(self):
        terms = self.search.get().lower().split()
        self.source_cb.configure(values=[k for k in self.catalog if all(t in k.lower() for t in terms)])

    def _source_changed(self):
        try:
            source = self.catalog[self.source.get()]
            self.source_image = indexed_sheet(self.sess.sources(), source)
            # Known job model relation, derived from the two boot tables; no invented IDs.
            model = source["entry"]
            if self.mode.get() == "Battle":
                from ..jobs.parser import parse_jobs_mobile, parse_jobs_android
                mobile = parse_jobs_mobile(self.sess.sources().files(source["slot"])["boot_data.dat"])
                android = {j["id"]: j.get("body", b"") for j in parse_jobs_android(self.sess.base().file("boot_data.dat")) if j}
                for job in mobile:
                    if not job:
                        continue
                    mb, ab = job.get("body", b""), android.get(job["id"], b"")
                    for k in (1, 3):
                        if len(mb) > k and len(ab) > k and mb[k] == source["entry"]:
                            model = ab[k]
            stem = f"fldchr{model}_{source['palette']}"
            self.target.set(stem)
            self._reset()
            self._donor_changed()
        except Exception as exc:
            self.source_image = None
            self.mapping = {}
            self.rows.delete(*self.rows.get_children())
            self.canvas.delete("all")
            self.status.configure(text=f"Source unavailable: {exc}")

    def _donor_image(self):
        key = self.donor.get()
        if key.startswith("Android | "):
            im = self.sess.base().original_image(key.split(" | ", 1)[1])
            if im is None:
                raise ValueError("Android donor cannot be decoded")
            return im
        return indexed_sheet(self.sess.sources(), self.catalog[key])

    def _donor_changed(self):
        try:
            from .character_recolor import donor_colors
            self.color_entry.configure(values=sorted({self._hex(c) for c in donor_colors(self._donor_image()).values()}))
            self._preview()
        except Exception as exc:
            self.status.configure(text=f"Donor unavailable: {exc}")

    @staticmethod
    def _hex(rgb):
        return "#" + "".join(f"{v:02X}" for v in rgb)

    def _reset(self):
        if self.source_image is not None:
            self.mapping = {str(i): list(rgb) for i, rgb, _ in palette_rows(self.source_image)}
            self._update_rows()
            self._preview()

    def _suggest(self):
        try:
            self.mapping = suggest_mapping(self.source_image, self._donor_image(), self.strategy.get())
            self._update_rows()
            self._preview()
        except Exception as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)

    def _update_rows(self):
        selected = self.rows.selection()
        self.rows.delete(*self.rows.get_children())
        for i, rgb, count in palette_rows(self.source_image):
            self.rows.insert("", "end", iid=str(i), text=str(i), values=(self._hex(rgb), self._hex(self.mapping[str(i)]), count))
        if selected and self.rows.exists(selected[0]):
            self.rows.selection_set(selected[0])

    def _select_color(self, _event=None):
        if self.rows.selection():
            self.color.set(self._hex(self.mapping[self.rows.selection()[0]]))

    def _edit(self):
        try:
            key = self.rows.selection()[0]
            value = self.color.get().strip().lstrip("#")
            if len(value) != 6:
                raise ValueError("Enter #RRGGBB")
            self.mapping[key] = [int(value[k:k+2], 16) for k in (0, 2, 4)]
            self._update_rows()
            self._preview()
        except (ValueError, IndexError) as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)

    def _item(self):
        if self.source_image is None or not re.fullmatch(r"fldchr\d+_\d+", self.target.get()):
            raise ValueError("Select a source and an output stem such as fldchr13_0")
        model, palette = map(int, self.target.get()[6:].split("_"))
        return PortItem("character", copy.deepcopy(self.catalog[self.source.get()]),
                        {"mode": "replace", "stem": self.target.get(), "id": model, "variant": palette},
                        {"spec": "auto", "menu_sheet": self.menu_sheet.get(),
                         "recolor": {"version": 1, "colors": copy.deepcopy(self.mapping),
                                     "source_sha256": sheet_fingerprint(self.source_image),
                                     "donor": self.donor.get(), "suggestion": self.strategy.get()}},
                        note="Experimental palette transfer; original Mobile geometry")

    def _preview(self):
        from .convert import convert_item
        if self.source_image is None:
            return
        try:
            recolored = apply_mapping(self.source_image, self.mapping)
            panels = [("Mobile source (2x)", self.source_image, 2), ("Donor (native pixels)", self._donor_image(), 1),
                      ("Recolored Mobile (2x)", recolored, 2)]
            notes = ["Choose the Android replacement destination to preview its converted layout."]
            if self.target.get():
                c = convert_item(self._item(), self.sess.sources(), self.sess.base(), encode_files=False)
                panels += [("Android layout: " + c.stem, c.image, 1)]
                panels += [("Menu: " + x.stem, x.image, 1) for x in c.extra]
                notes = c.notes
                if c.stem not in self.sess.base().stems():
                    notes.append("new file: existing gameplay must reference this model/palette to display it")
            self.canvas.delete("all")
            self._photos = []
            x = 8
            height = 0
            for label, im, scale in panels:
                im = im.convert("RGBA")
                if scale > 1:
                    from PIL import Image
                    im = im.resize((im.width*scale, im.height*scale), Image.Resampling.NEAREST)
                photo = ImageTk.PhotoImage(im)
                self._photos.append(photo)
                self.canvas.create_text(x, 8, text=label, fill="white", anchor="nw")
                self.canvas.create_image(x, 32, image=photo, anchor="nw")
                x += im.width+18
                height = max(height, im.height+42)
            self.canvas.configure(scrollregion=(0, 0, x, height))
            self.status.configure(text="; ".join(notes) + ". Replaces artwork only; job availability and gameplay rules are unchanged.")
        except Exception as exc:
            self.canvas.delete("all")
            self.status.configure(text=f"Conversion unavailable: {exc}")

    def _add(self):
        try:
            item = self._item()
            from .convert import convert_item
            convert_item(item, self.sess.sources(), self.sess.base(), encode_files=False)
            self.sess.portset.items.append(item)
            self.sess.changed()
            self.status.configure(text=f"Added {self.target.get()}. Use Port Output to save the set or build a new OBB / FFSeraph folder.")
        except Exception as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)

    def _save(self):
        try:
            item = self._item()
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", initialfile="character_recolor.json")
            if path:
                paths = dict(self.sess.portset.sources)
                label = item.source["slot"]
                sp = self.sess._sp_path(label)
                if sp:
                    paths[label] = sp
                save_portset(PortSet(items=[item], name="Character Lab recolor", sources=paths), path)
                self.status.configure(text=f"Saved recipe: {path}")
        except Exception as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)

    def _load(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Port set recipe", "*.json")])
        if not path:
            return
        try:
            ps = load_portset(path)
            if len(ps.items) != 1 or ps.items[0].kind != "character":
                raise ValueError("Choose a Character Lab recipe containing one character")
            it = ps.items[0]
            from .session import slot_label
            loaded_source = dict(it.source)
            loaded_source["slot"] = slot_label(loaded_source.get("slot", ""))
            key = next((k for k,v in self.catalog.items() if v == loaded_source), None)
            if key is None:
                raise ValueError("Load the recipe's scratchpad and choose Field or Battle, then load the recipe again")
            self.source.set(key)
            self._source_changed()
            self.target.set(it.target.get("stem", ""))
            recipe = it.options.get("recolor") or {"version": 1, "colors": {}}
            if recipe.get("version") != 1:
                raise ValueError("Unsupported character recolor recipe")
            if recipe.get("source_sha256") and recipe["source_sha256"] != sheet_fingerprint(self.source_image):
                raise ValueError("Recipe source sheet/palette has changed")
            apply_mapping(self.source_image, recipe["colors"])
            self.mapping = {str(i): list(rgb) for i, rgb, _ in palette_rows(self.source_image)}
            self.mapping.update(recipe["colors"])
            if recipe.get("donor") in self.donor_cb.cget("values"):
                self.donor.set(recipe["donor"])
            self.menu_sheet.set(bool(it.options.get("menu_sheet", True)))
            self._update_rows()
            self._preview()
        except Exception as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)

    def _export(self):
        try:
            item = self._item()
            from .build import plan, write_ffseraph
            p = plan(PortSet(items=[item]), self.sess.sources(), self.sess.base(), strict=True)
            if p.errors:
                raise ValueError("; ".join(p.errors))
            path = filedialog.askdirectory(parent=self, title="New folder for replacement assets")
            if path:
                base = self.sess.base()
                protected = [Path(v).resolve() for v in (base.proper_dir, getattr(base.raw, "root", None),
                             getattr(self.data, "obb_path", None)) if v and Path(v).is_dir()]
                if Path(path).resolve() in protected:
                    raise ValueError("Choose a separate output folder to preserve the source assets")
                result = write_ffseraph(p, path)
                save_portset(PortSet(items=[item], name="Character Lab export"), str(Path(path)/"character_recolor.json"))
                self.status.configure(text=f"Wrote {len(result['written'])} replacement files + recipe to {path}. Copy both .dat and .png into a separate FFSeraph asset folder, or use Port Output for a new OBB.")
        except Exception as exc:
            messagebox.showerror(self.LABEL, str(exc), parent=self)
