"""Ports section of the workbench: pick Mobile assets, decide how each one is converted,
preview it against the Android original, collect a port set, and write it out.

* **Port Builder** — asset browser (Mobile chapters + the OBB's Mobile leftovers), the
  conversion options of the selected asset, three previews (Mobile | converted | Android
  original) and the port set list.
* **Port Output** — check the whole set, then write a ported ``main.obb``, an FFSeraph
  folder and/or an FFSmith bundle (threaded, with a log).

The services live in :mod:`ffd.ports`; these views only drive them.
"""

from __future__ import annotations

import copy
import os
import threading
import traceback

from ..gui_stub import tk, ttk, filedialog, messagebox
from ..gui_core.base import TabBase
from ..gui_core.image_panel import ImagePanel
from .model import PortItem, KINDS, DEFAULTS, target_stem
from .sources import PICTURE_PACKS
from .session import get_session

KIND_LABELS = [("monster", "Monsters"), ("battle_bg", "Battle backgrounds"), ("character", "Characters"),
               ("tileset", "Tilesets"), ("picture", "Pictures")]
LABEL_TO_KIND = {v: k for k, v in KIND_LABELS}

#: Android families whose sheets are read by sub-rectangle from animation / layout data
RECT_FAMILIES = {"feimg": "feanm.dat", "sysimg": "layout.dat / sysanm.dat", "sys_etc_img": "layout.dat",
                 "efcimg": "btlefc_sp.dat"}

PLACEMENT_KEYS = ("scale", "crop", "canvas", "canvas_size", "h_align", "v_align", "offset", "fill",
                  "fill_color", "frame")
ENCODING_KEYS = ("container", "filter", "logical")


def _mappings_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sprites", "mappings")


def _spec_names():
    d = _mappings_dir()
    return sorted(x for x in os.listdir(d) if x.endswith(".json")) if os.path.isdir(d) else []


def _tileset_mappings(data):
    from ..tilesets.matching import loaded_mapping_tables
    return loaded_mapping_tables(data.cpk_to_mc(), data.cpk_to_mc_overrides(),
                                 data.sp_slots, getattr(data, "sp_paths", {}))


def _recipe_item(key, recipe, slots):
    chapter, entry, palette = recipe["sources"][0]
    slot = slots.get(chapter)
    if slot is None:
        return None
    mc, variant = recipe["target"]
    return PortItem("tileset", {"slot": slot, "pack": "cpk", "entry": entry, "palette": palette},
                    {"id": mc, "variant": variant, "mode": "replace"},
                    {"tileset_recipe": key, "fill_from_android": False}, note=recipe["label"])


class PortBuilderTab(TabBase):
    LABEL = "Port Builder"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._refresh_set)
        self.editing = None          # id of the port-set item loaded in the editor
        self.draft = None            # PortItem being edited
        self._after = None
        self._build()
        self._show_rows(self._kind())
        self._refresh_set()
        self.after_idle(self._reload_assets)

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=6, pady=(6, 2))
        ttk.Label(top, text="Port set").pack(side="left")
        self.name_var = tk.StringVar(value=self.sess.portset.name)
        ne = ttk.Entry(top, textvariable=self.name_var, width=24)
        ne.pack(side="left", padx=(4, 4))
        ne.bind("<FocusOut>", lambda _e: self._rename())
        for txt, cmd in (("New", self._new), ("Open…", self._open), ("Save", self._save),
                         ("Save as…", lambda: self._save(ask=True))):
            ttk.Button(top, text=txt, command=cmd).pack(side="left", padx=1)
        from ..tilesets.recipes import recipes
        recipe_button = ttk.Menubutton(top, text="Tileset recipes")
        recipe_menu = tk.Menu(recipe_button, tearoff=False)
        recipe_button.configure(menu=recipe_menu)
        for approved in (True, False):
            if not approved:
                recipe_menu.add_separator()
            for key, recipe in recipes().items():
                if recipe["approved"] == approved:
                    prefix = "" if approved else "Scoped · " if recipe.get("reviewed") else "Review · "
                    label = prefix + recipe["label"]
                    recipe_menu.add_command(label=label, command=lambda name=key: self._load_recipe(name))
        recipe_button.pack(side="left", padx=3)
        ttk.Button(top, text="Add approved conversions", command=self._add_approved_conversions).pack(side="left", padx=1)
        self.dirty_lbl = ttk.Label(top, text="", foreground="#a60")
        self.dirty_lbl.pack(side="left", padx=6)
        ttk.Button(top, text="Raw folder…", command=self._choose_raw).pack(side="right", padx=1)
        ttk.Button(top, text="Base main.obb…", command=self._choose_obb).pack(side="right", padx=1)
        self.base_lbl = ttk.Label(top, text="", foreground="#666")
        self.base_lbl.pack(side="right", padx=6)

        vp = ttk.Panedwindow(self, orient="vertical")
        vp.pack(fill="both", expand=True, padx=6, pady=4)
        hp = ttk.Panedwindow(vp, orient="horizontal")
        vp.add(hp, weight=4)

        # -- left: asset browser
        left = ttk.Frame(hp)
        hp.add(left, weight=1)
        row = ttk.Frame(left)
        row.pack(fill="x")
        self.kind_var = tk.StringVar(value="Monsters")
        kcb = ttk.Combobox(row, textvariable=self.kind_var, values=[l for _k, l in KIND_LABELS],
                           state="readonly", width=18)
        kcb.pack(side="left")
        kcb.bind("<<ComboboxSelected>>", lambda _e: self._reload_assets())
        self.pack_var = tk.StringVar(value=PICTURE_PACKS[0])
        self.pack_cb = ttk.Combobox(row, textvariable=self.pack_var, values=list(PICTURE_PACKS),
                                    state="readonly", width=12)
        self.pack_cb.pack(side="left", padx=2)
        self.pack_cb.bind("<<ComboboxSelected>>", lambda _e: self._reload_assets())
        row2 = ttk.Frame(left)
        row2.pack(fill="x", pady=2)
        self.slot_var = tk.StringVar(value="All sources")
        self.slot_cb = ttk.Combobox(row2, textvariable=self.slot_var, state="readonly", width=22)
        self.slot_cb.pack(side="left")
        self.slot_cb.bind("<<ComboboxSelected>>", lambda _e: self._reload_assets())
        ttk.Button(row2, text="↻", width=3, command=lambda: (self.sess._data_changed(),
                                                             self._reload_assets())).pack(side="left", padx=2)
        ttk.Button(left, text="Select all assets", command=self._select_all_assets).pack(anchor="w", pady=(0, 2))
        self.tree = ttk.Treeview(left, columns=("pal", "android"), show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="asset")
        self.tree.heading("pal", text="palettes")
        self.tree.heading("android", text="Android")
        self.tree.column("#0", width=150)
        self.tree.column("pal", width=56, anchor="center")
        self.tree.column("android", width=90)
        ys = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_asset)
        self.tree.bind("<Control-a>", self._select_all_assets)

        # -- centre: previews
        mid = ttk.Panedwindow(hp, orient="vertical")
        hp.add(mid, weight=3)
        self.panels = {}
        for key, title in (("mobile", "Mobile (source)"), ("converted", "Converted (what the port writes)"),
                           ("android", "Android original")):
            f = ttk.LabelFrame(mid, text=title)
            p = ImagePanel(f)
            p.pack(fill="both", expand=True)
            mid.add(f, weight=1)
            self.panels[key] = p

        # -- right: options
        right = ttk.Frame(hp)
        hp.add(right, weight=1)
        self._build_form(right)

        # -- bottom: the port set
        bot = ttk.LabelFrame(vp, text="Port set")
        vp.add(bot, weight=1)
        self.set_tree = ttk.Treeview(bot, columns=("on", "kind", "source", "target", "mode", "note"),
                                     show="headings", selectmode="extended", height=6)
        for c, w in (("on", 34), ("kind", 80), ("source", 230), ("target", 140), ("mode", 60), ("note", 260)):
            self.set_tree.heading(c, text=c)
            self.set_tree.column(c, width=w, anchor="w")
        sys_ = ttk.Scrollbar(bot, orient="vertical", command=self.set_tree.yview)
        self.set_tree.configure(yscrollcommand=sys_.set)
        btns = ttk.Frame(bot)
        btns.pack(side="bottom", fill="x", padx=2, pady=2)
        for txt, cmd in (("Edit", self._edit_selected), ("On / off", self._toggle_selected),
                         ("Duplicate", self._duplicate_selected), ("Up", lambda: self._move(-1)),
                         ("Down", lambda: self._move(1)), ("Remove", self._remove_selected)):
            ttk.Button(btns, text=txt, command=cmd, width=10).pack(side="left", padx=1)
        self.set_tree.pack(side="left", fill="both", expand=True)
        sys_.pack(side="left", fill="y")
        self.set_tree.bind("<Double-1>", lambda _e: self._edit_selected())

    def _build_form(self, parent):
        canvas = tk.Canvas(parent, highlightthickness=0, width=300)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        form = ttk.Frame(canvas)
        form.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=form, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.form = form
        self.v = {}

        def var(key, default=""):
            self.v[key] = tk.StringVar(value=str(default))
            self.v[key].trace_add("write", lambda *_a: self._schedule_preview())
            return self.v[key]

        r = 0

        def row(label, widget_fn, key=None):
            nonlocal r
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", padx=2, pady=1)
            w = widget_fn(form)
            w.grid(row=r, column=1, sticky="ew", padx=2, pady=1)
            if key:
                self._rows[key] = (form.grid_slaves(row=r, column=0)[0], w)
            r += 1
            return w

        self._rows = {}
        ttk.Label(form, text="Target", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w"); r += 1
        row("mode", lambda f: ttk.Combobox(f, textvariable=var("mode", "replace"), values=("replace", "add"),
                                           state="readonly", width=10), "mode")
        row("id", lambda f: ttk.Spinbox(f, from_=0, to=4095, textvariable=var("id", 0), width=8), "id")
        row("variant", lambda f: ttk.Spinbox(f, from_=0, to=31, textvariable=var("variant", 0), width=8), "variant")
        row("stem", lambda f: ttk.Entry(f, textvariable=var("stem", ""), width=18), "stem")
        row("rewire monsters", lambda f: ttk.Entry(f, textvariable=var("rewire", ""), width=18), "rewire")
        self._rewire_btn = ttk.Button(form, text="Monsters showing the replaced model", command=self._fill_rewire)
        self._rewire_btn.grid(row=r, column=0, columnspan=2, sticky="ew", padx=2); r += 1

        ttk.Label(form, text="Placement", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w",
                                                                                  pady=(6, 0)); r += 1
        row("scale (whole)", lambda f: ttk.Spinbox(f, from_=1, to=6, textvariable=var("scale", 2), width=8), "scale")
        row("crop", lambda f: ttk.Combobox(f, textvariable=var("crop", "none"), values=("none", "content"),
                                           state="readonly", width=10), "crop")
        row("canvas", lambda f: ttk.Combobox(f, textvariable=var("canvas", "own"),
                                             values=("own", "pow2", "android", "custom"), state="readonly",
                                             width=10), "canvas")
        row("canvas w×h", lambda f: ttk.Entry(f, textvariable=var("canvas_size", ""), width=12), "canvas_size")
        row("h align", lambda f: ttk.Combobox(f, textvariable=var("h_align", "left"),
                                              values=("left", "center", "right"), state="readonly", width=10),
            "h_align")
        row("v align", lambda f: ttk.Combobox(f, textvariable=var("v_align", "top"),
                                              values=("top", "center", "bottom"), state="readonly", width=10),
            "v_align")
        row("offset x,y", lambda f: ttk.Entry(f, textvariable=var("offset", "0,0"), width=12), "offset")
        row("fill", lambda f: ttk.Combobox(f, textvariable=var("fill", "none"),
                                           values=("none", "color", "edge", "wrap", "mirror"), state="readonly",
                                           width=10), "fill")
        row("fill r,g,b,a", lambda f: ttk.Entry(f, textvariable=var("fill_color", "0,0,0,255"), width=14),
            "fill_color")
        row("frame", lambda f: ttk.Spinbox(f, from_=0, to=63, textvariable=var("frame", 0), width=8), "frame")
        row("mapping spec", lambda f: ttk.Combobox(f, textvariable=var("spec", "auto"), width=22,
                                                   values=["auto"] + _spec_names()), "spec")
        self.v["menu_sheet"] = tk.BooleanVar(value=True)
        self.v["menu_sheet"].trace_add("write", lambda *_a: self._schedule_preview())
        row("menu sheet", lambda f: ttk.Checkbutton(f, text="also the _1 menu sheet (job sheets)",
                                                    variable=self.v["menu_sheet"]), "menu_sheet")
        self.v["use_build"] = tk.BooleanVar(value=True)
        self.v["use_build"].trace_add("write", lambda *_a: self._schedule_preview())
        row("tileset build", lambda f: ttk.Checkbutton(f, text="use saved build / palette",
                                                       variable=self.v["use_build"]), "use_build")
        self.v["fill_from_android"] = tk.BooleanVar(value=True)
        self.v["fill_from_android"].trace_add("write", lambda *_a: self._schedule_preview())
        row("empty tiles", lambda f: ttk.Checkbutton(f, text="fill from Android",
                                                     variable=self.v["fill_from_android"]), "fill_from_android")

        ttk.Label(form, text="Encoding", font=("TkDefaultFont", 9, "bold")).grid(row=r, column=0, sticky="w",
                                                                                 pady=(6, 0)); r += 1
        row("container", lambda f: ttk.Combobox(f, textvariable=var("container", "auto"),
                                                values=("auto", "ICP", "INP", "PNG"), state="readonly", width=10),
            "container")
        row("GL filter", lambda f: ttk.Combobox(f, textvariable=var("filter", "auto"),
                                                values=("auto", "1 nearest", "0 linear"), state="readonly",
                                                width=10), "filter")
        row("logical size", lambda f: ttk.Combobox(f, textvariable=var("logical", "content"),
                                                   values=("content", "canvas", "original", "custom"),
                                                   width=10), "logical")
        row("logical w×h", lambda f: ttk.Entry(f, textvariable=var("logical_size", ""), width=12), "logical_size")
        self.v["note"] = tk.StringVar()
        row("note", lambda f: ttk.Entry(f, textvariable=self.v["note"], width=22))

        bar = ttk.Frame(form)
        bar.grid(row=r, column=0, columnspan=2, sticky="ew", pady=6); r += 1
        self.defaults_btn = ttk.Button(bar, text="Defaults", command=self._defaults, state="disabled")
        self.defaults_btn.pack(side="left", padx=1)
        self.add_btn = ttk.Button(bar, text="Add to set", command=self._add, state="disabled")
        self.add_btn.pack(side="left", padx=1)
        self.update_btn = ttk.Button(bar, text="Update item", command=self._update, state="disabled")
        self.update_btn.pack(side="left", padx=1)
        self.msg = ttk.Label(form, text="", wraplength=290, justify="left", foreground="#555")
        self.msg.grid(row=r, column=0, columnspan=2, sticky="w"); r += 1
        form.grid_columnconfigure(1, weight=1)

    # ------------------------------------------------------------------ data
    def on_data_change(self):
        if hasattr(self, "tree"):
            self.after_idle(self._reload_assets)

    def _kind(self) -> str:
        return LABEL_TO_KIND.get(self.kind_var.get(), "monster")

    def _reload_assets(self):
        try:
            src = self.sess.sources()
            base = self.sess.base()
        except Exception as e:
            self.base_lbl.configure(text=f"sources: {e}")
            return
        self.base_lbl.configure(text=self.sess.describe_base())
        kind = self._kind()
        if self.draft is None or self.draft.kind != kind:
            self._show_rows(kind)
        if kind == "picture":
            self.pack_cb.pack(side="left", padx=2)
        else:
            self.pack_cb.pack_forget()
        slots = src.labels()
        self.slot_cb.configure(values=["All sources"] + slots)
        if self.slot_var.get() not in ["All sources"] + slots:
            self.slot_var.set("All sources")
        self.tree.delete(*self.tree.get_children())
        self._meta_for.clear()
        stems = base.stems()
        fam = KINDS[kind][0]
        mappings = _tileset_mappings(self.data) if kind == "tileset" else None
        for slot in slots:
            if self.slot_var.get() not in ("All sources", slot):
                continue
            pack = {"monster": "ene.dat", "battle_bg": "bganm.dat", "character": "chpk.dat",
                    "tileset": "cpk", "picture": self.pack_var.get()}[kind]
            try:
                ents = src.entries(slot, pack) if (pack.split("#")[0] in src.files(slot) or pack == "cpk") else []
            except Exception:
                ents = []
            if not ents:
                continue
            sid = self.tree.insert("", "end", text=slot, open=self.slot_var.get() != "All sources",
                                   values=(len(ents), ""))
            for e, pals, _k in ents:
                and_txt = ""
                if fam:
                    t = self._default_target(kind, slot, pack, e, 0, mappings=mappings)
                    st = f"{fam}{t.get('id', e)}_{t.get('variant', 0)}"
                    and_txt = st if st in stems else f"({st} new)"
                eid = self.tree.insert(sid, "end", text=f"#{e}", values=(pals, and_txt),
                                       tags=("asset",))
                self._meta_for[eid] = (slot, pack, e, 0)
                for p in range(pals if pals > 1 else 0):
                    pid = self.tree.insert(eid, "end", text=f"palette {p}", values=("", ""), tags=("asset",))
                    self._meta_for[pid] = (slot, pack, e, p)
        self._on_asset()

    @property
    def _meta_for(self):
        if not hasattr(self, "_meta"):
            self._meta = {}
        return self._meta

    # ------------------------------------------------------------------ editor
    def _select_all_assets(self, _e=None):
        assets = []
        for chapter in self.tree.get_children():
            self.tree.item(chapter, open=True)
            assets.extend(self.tree.get_children(chapter))
        self.tree.selection_set(assets)
        if assets:
            self.tree.focus(assets[0])
            self.tree.focus_set()
        return "break"

    def _asset_selection(self):
        selected = set(self.tree.selection())
        # Use browser order and count an asset row and its palette 0 child once.
        return list(dict.fromkeys(source for iid, source in self._meta_for.items() if iid in selected))

    def _asset_item(self, source, mappings=None):
        slot, pack, entry, pal = source
        kind = self._kind()
        return PortItem(kind, {"slot": slot, "pack": pack, "entry": entry, "palette": pal},
                        self._default_target(kind, slot, pack, entry, pal, mappings=mappings))

    def _on_asset(self, _e=None):
        assets = self._asset_selection()
        if len(assets) > 1 or (not assets and self.tree.selection()):
            self.editing = self.draft = None
            self.update_btn.configure(state="disabled")
            self.defaults_btn.configure(state="disabled")
            self.add_btn.configure(text=f"Add selected ({len(assets)})" if assets else "Add to set",
                                   state="normal" if assets else "disabled")
            for panel in self.panels.values():
                panel.show(None, "")
            self.msg.configure(text="Each selected asset uses its own default target and options." if assets else "")
            return
        if not assets:
            if self.draft is None:
                self.add_btn.configure(text="Add to set", state="disabled")
                self.msg.configure(text="")
            return
        self.editing = None
        self.update_btn.configure(state="disabled")
        self._load_item(self._asset_item(assets[0]))

    def _default_target(self, kind, slot, pack, entry, pal, *, mappings=None) -> dict:
        if kind == "picture":
            stems = {"img_etc.dat": {1: "TitleLogo"}}.get(pack, {})
            if pack == "feimg.dat":
                return {"stem": f"feimg{entry}_{pal}", "mode": "replace"}
            if pack == "ene.dat":
                return {"stem": f"mon{entry}_{pal}", "mode": "replace"}
            if entry in stems:
                return {"stem": stems[entry], "mode": "replace"}
            return {"stem": f"mobile_{os.path.splitext(pack.replace('#', '_'))[0]}{entry}_{pal}", "mode": "add"}
        if kind == "tileset":
            from ..tilesets.matching import resolve_forward, source_chapter
            paths = getattr(self.data, "sp_paths", {})
            table, overrides = mappings if mappings is not None else _tileset_mappings(self.data)
            chapter = source_chapter(paths, slot)
            match = resolve_forward(table, chapter, entry, pal, overrides)
            return {"id": match.mc_id, "variant": match.variant, "mode": "replace"}
        return {"id": entry, "variant": pal, "mode": "replace"}

    def _load_item(self, item: PortItem):
        self.draft = copy.deepcopy(item)
        self.add_btn.configure(text="Add to set", state="normal")
        self.defaults_btn.configure(state="normal")
        self._loading = True
        try:
            o = DEFAULTS.get(item.kind, {}).copy()
            o.update(item.options)
            t = item.target
            self.v["mode"].set(t.get("mode", "replace"))
            self.v["id"].set("" if t.get("id") is None else str(t.get("id")))
            self.v["variant"].set(str(t.get("variant", 0)))
            self.v["stem"].set(t.get("stem", "") or "")
            self.v["rewire"].set(",".join(str(x) for x in t.get("rewire") or []))
            for k in ("scale", "crop", "canvas", "h_align", "v_align", "fill", "frame", "container", "spec"):
                if k in self.v:
                    self.v[k].set(str(o.get(k, self.v[k].get())))
            self.v["canvas_size"].set(",".join(str(x) for x in (o.get("canvas_size") or [])))
            self.v["offset"].set(",".join(str(x) for x in (o.get("offset") or [0, 0])))
            self.v["fill_color"].set(",".join(str(x) for x in (o.get("fill_color") or [0, 0, 0, 255])))
            f = o.get("filter", "auto")
            self.v["filter"].set({1: "1 nearest", 0: "0 linear"}.get(f, "auto") if f != "auto" else "auto")
            lg = o.get("logical", "content")
            if isinstance(lg, (list, tuple)):
                self.v["logical"].set("custom")
                self.v["logical_size"].set(f"{lg[0]},{lg[1]}")
            else:
                self.v["logical"].set(lg)
                self.v["logical_size"].set("")
            self.v["use_build"].set(bool(o.get("use_build", True)))
            self.v["fill_from_android"].set(bool(o.get("fill_from_android", True)))
            self.v["menu_sheet"].set(bool(o.get("menu_sheet", True)))
            self.v["note"].set(item.note)
        finally:
            self._loading = False
        self._show_rows(item.kind)
        self._preview()

    def _show_rows(self, kind):
        shown = {"mode", "variant"}
        if kind == "picture":
            shown |= {"stem"}
        else:
            shown |= {"id"}
        if kind == "monster":
            shown |= {"rewire"}
        if kind in ("monster", "battle_bg", "picture"):
            shown |= set(PLACEMENT_KEYS) - ({"frame"} if kind != "battle_bg" else set())
        if kind == "character":
            shown |= {"spec", "menu_sheet"}
        if kind == "tileset":
            shown |= {"use_build", "fill_from_android"}
        shown |= {"container", "filter", "logical", "logical_size"}
        for key, (lbl, w) in self._rows.items():
            if key in shown:
                lbl.grid()
                w.grid()
            else:
                lbl.grid_remove()
                w.grid_remove()
        if kind == "monster":
            self._rewire_btn.grid()
        else:
            self._rewire_btn.grid_remove()

    def _ints(self, key, n):
        try:
            vals = [int(x) for x in self.v[key].get().replace("x", ",").replace("×", ",").split(",") if x.strip()]
            return vals[:n] if len(vals) >= n else None
        except ValueError:
            return None

    def _collect(self) -> PortItem:
        it = copy.deepcopy(self.draft)
        kind = it.kind
        t = {"mode": self.v["mode"].get(), "variant": int(self.v["variant"].get() or 0)}
        if kind == "picture":
            t["stem"] = self.v["stem"].get().strip()
        else:
            idv = self.v["id"].get().strip()
            t["id"] = None if idv in ("", "*") else int(idv)
        if kind == "monster" and self.v["rewire"].get().strip():
            t["rewire"] = [int(x) for x in self.v["rewire"].get().replace(" ", "").split(",") if x]
        it.target = t
        o = {}
        if kind in ("monster", "battle_bg", "picture"):
            o["scale"] = int(self.v["scale"].get() or 1)
            o["crop"] = self.v["crop"].get()
            o["canvas"] = self.v["canvas"].get()
            cs = self._ints("canvas_size", 2)
            if cs:
                o["canvas_size"] = cs
            o["h_align"] = self.v["h_align"].get()
            o["v_align"] = self.v["v_align"].get()
            o["offset"] = self._ints("offset", 2) or [0, 0]
            o["fill"] = self.v["fill"].get()
            fc = self._ints("fill_color", 4)
            if fc:
                o["fill_color"] = fc
            if kind == "battle_bg":
                o["frame"] = int(self.v["frame"].get() or 0)
        if kind == "character":
            o["spec"] = self.v["spec"].get() or "auto"
            o["menu_sheet"] = bool(self.v["menu_sheet"].get())
        if kind == "tileset":
            o["use_build"] = bool(self.v["use_build"].get())
            o["fill_from_android"] = bool(self.v["fill_from_android"].get())
            if it.options.get("tileset_recipe"):
                o["tileset_recipe"] = it.options["tileset_recipe"]
        o["container"] = self.v["container"].get()
        f = self.v["filter"].get()
        o["filter"] = "auto" if f == "auto" else int(f.split()[0])
        lg = self.v["logical"].get()
        o["logical"] = (self._ints("logical_size", 2) or "content") if lg == "custom" else lg
        it.options = o
        it.note = self.v["note"].get()
        return it

    def _schedule_preview(self):
        if getattr(self, "_loading", False) or self.draft is None:
            return
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(200, self._preview)

    def _preview(self):
        self._after = None
        if self.draft is None:
            return
        try:
            it = self._collect()
        except Exception as e:
            self.msg.configure(text=f"options: {e}")
            return
        base, src = self.sess.base(), self.sess.sources()
        stem = target_stem(it)
        fam = KINDS[it.kind][0]
        if stem is None and fam:
            try:
                stem = f"{fam}{base.free_id(fam)}_{it.target.get('variant', 0)}"
            except Exception as e:
                stem = None
                self.msg.configure(text=str(e))
        from .convert import convert_item
        notes = []
        try:
            c = convert_item(it, src, base, self.sess.ctx(), stem=stem, encode_files=False)
        except Exception as e:
            self.panels["converted"].show(None, "")
            self.msg.configure(text=f"cannot convert: {e}")
            traceback.print_exc()
            return
        self.panels["mobile"].show(c.source_image,
                                   f"{it.source.get('slot')} {it.source.get('pack')} #{it.source.get('entry')} "
                                   f"palette {it.source.get('palette', 0)}  "
                                   f"{c.source_image.width}x{c.source_image.height}" if c.source_image else "")
        self.panels["converted"].show(c.image, f"{c.stem}  {c.image.width}x{c.image.height}  {c.container} "
                                               f"filter {c.filter}  logical {c.logical[0]}x{c.logical[1]}")
        cmp_stem = c.stem if it.target.get("mode") == "replace" else (
            f"{fam}{it.source.get('entry')}_{it.source.get('palette', 0)}" if fam else c.stem)
        orig = base.original_image(cmp_stem)
        meta = base.meta(cmp_stem)
        self.panels["android"].show(orig, f"{cmp_stem}  " + (
            f"{meta.get('container')} filter {meta.get('filter')} size {meta.get('size')} logical "
            f"{meta.get('logical')} ({meta.get('source')})" if orig is not None else "not in the Android base"))
        notes += c.notes
        from .android import family_of
        famc = family_of(c.stem)
        if famc in RECT_FAMILIES:
            notes.append(f"{famc} sheets are read by sub-rectangle ({RECT_FAMILIES[famc]}): a whole-image "
                         f"replacement only lines up where the Mobile layout matches.")
        if it.kind == "battle_bg" and orig is not None and orig.size != c.image.size:
            notes.append(f"the Android original is {orig.width}x{orig.height}")
        if it.target.get("mode") == "add" and it.kind not in ("monster",):
            notes.append("add mode writes a new file; nothing in the game points at it yet")
        self.msg.configure(text="\n".join(notes))

    def _fill_rewire(self):
        if self.draft is None:
            return
        from .build import rewire_candidates
        e, p = self.draft.source.get("entry"), self.draft.source.get("palette", 0)
        try:
            ids = rewire_candidates(self.sess.base(), int(e), int(p))
        except Exception as ex:
            messagebox.showerror("Rewire", str(ex))
            return
        self.v["rewire"].set(",".join(str(i) for i in ids))
        if not ids:
            self.msg.configure(text=f"no Android monster record shows mon{e}_{p}")

    def _defaults(self):
        if self.draft is not None:
            d = copy.deepcopy(self.draft)
            d.options = {}
            self._load_item(d)

    def _recipe_slots(self, sources, context):
        from ..tilesets.matching import source_chapter
        slots = {}
        paths = context.get("sp_paths", {})
        for slot in sources.slots:
            slots.setdefault(source_chapter(paths, slot), slot)
        return slots

    def _load_recipe(self, key):
        from ..tilesets.recipes import recipes
        recipe = recipes()[key]
        slots = self._recipe_slots(self.sess.sources(), self.sess.ctx())
        item = _recipe_item(key, recipe, slots)
        if item is None:
            chapter = recipe["sources"][0][0]
            messagebox.showinfo("Tileset recipe", f"Load the {chapter} Mobile scratchpad to use this recipe.")
            return
        self.kind_var.set(dict(KIND_LABELS)["tileset"])
        self.slot_var.set(item.source["slot"])
        self.editing = None
        self.update_btn.configure(state="disabled")
        self._reload_assets()
        self._load_item(item)

    def _add_approved_conversions(self):
        from ..tilesets.recipes import recipes
        from .convert import convert_item

        title = "Approved conversions"
        try:
            sources, base, context = self.sess.sources(), self.sess.base(), self.sess.ctx()
        except Exception as exc:
            messagebox.showerror(title, str(exc), parent=self)
            return
        slots = self._recipe_slots(sources, context)
        items = self.sess.portset.items
        active = {target_stem(item) for item in items if item.enabled}
        added, unavailable = [], []
        duplicates = scoped = conflicts = 0
        old_cursor = self.cget("cursor")
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            for key, recipe in recipes().items():
                if not (recipe["approved"] or recipe.get("reviewed")):
                    continue
                item = _recipe_item(key, recipe, slots)
                if item is None:
                    chapter = recipe["sources"][0][0]
                    unavailable.append(f"{recipe['label']}: load the {chapter} Mobile scratchpad.")
                    continue
                stem = target_stem(item)
                if any(old.kind == item.kind and old.source == item.source and target_stem(old) == stem
                       and old.target.get("mode", "replace") == "replace"
                       and old.options.get("tileset_recipe") == key
                       and old.options.get("fill_from_android") is False for old in items):
                    duplicates += 1
                    continue
                try:
                    convert_item(item, sources, base, context, encode_files=False)
                except Exception as exc:
                    unavailable.append(f"{stem}: {exc}")
                    continue
                if not recipe["approved"] or recipe.get("parameters", {}).get("map_scope"):
                    item.enabled = False
                    item.note += " · map-scoped"
                    scoped += 1
                elif stem in active:
                    item.enabled = False
                    conflicts += 1
                else:
                    active.add(stem)
                added.append(item)
        finally:
            self.configure(cursor=old_cursor)
        self._append_batch(added)
        summary = [f"Added {len(added)} approved conversions."]
        if duplicates:
            summary.append(f"{duplicates} already in the set.")
        if scoped:
            summary.append(f"{scoped} added disabled for their reviewed map scopes.")
        if conflicts:
            summary.append(f"{conflicts} added disabled because their targets already have an enabled item.")
        if unavailable:
            summary.append(f"{len(unavailable)} unavailable with the current files.")
            summary.extend(unavailable[:6])
            if len(unavailable) > 6:
                summary.append(f"… and {len(unavailable) - 6} more.")
        messagebox.showinfo(title, "\n".join(summary), parent=self)

    def _add(self):
        assets = self._asset_selection()
        if len(assets) > 1:
            self._add_assets(assets)
            return
        if self.draft is None:
            return
        it = self._collect()
        it.id = PortItem(it.kind, {}).id
        self.sess.portset.items.append(it)
        self.sess.changed()
        self.editing = it.id
        self.update_btn.configure(state="normal")
        self._select_in_set(it.id)

    def _add_assets(self, assets):
        def identity(item, stem):
            s = item.source
            return (item.kind, s.get("slot"), s.get("pack"), str(s.get("entry")),
                    str(s.get("palette", 0)), stem)

        items = self.sess.portset.items
        existing, active_targets = set(), set()
        for item in items:
            stem = target_stem(item)
            existing.add(identity(item, stem))
            if item.enabled and stem:
                active_targets.add(stem)

        mappings = _tileset_mappings(self.data) if self._kind() == "tileset" else None
        added, duplicates, disabled = [], 0, 0
        for source in assets:
            item = self._asset_item(source, mappings)
            stem = target_stem(item)
            key = identity(item, stem)
            if key in existing:
                duplicates += 1
                continue
            existing.add(key)
            if stem in active_targets:
                item.enabled = False
                disabled += 1
            elif stem:
                active_targets.add(stem)
            added.append(item)

        self._append_batch(added)
        summary = [f"Added {len(added)} items."]
        if duplicates:
            summary.append(f"{duplicates} already in the set.")
        if disabled:
            summary.append(f"{disabled} added off because their targets already have an enabled item.")
        self.msg.configure(text=" ".join(summary))

    def _append_batch(self, items):
        if not items:
            return
        self.sess.portset.items.extend(items)
        self.sess.changed()
        self.set_tree.selection_set([item.id for item in items])
        self.set_tree.see(items[0].id)

    def _update(self):
        if self.draft is None or self.editing is None:
            return
        old = self.sess.portset.find(self.editing)
        if old is None:
            return
        it = self._collect()
        it.id, it.enabled = old.id, old.enabled
        idx = self.sess.portset.items.index(old)
        self.sess.portset.items[idx] = it
        self.sess.changed()
        self._select_in_set(it.id)

    # ------------------------------------------------------------------ the set
    def _refresh_set(self):
        if not hasattr(self, "set_tree"):
            return
        ps = self.sess.portset
        self.name_var.set(ps.name)
        self.dirty_lbl.configure(text=("● unsaved" if self.sess.dirty else "") +
                                      (f"  {os.path.basename(self.sess.path)}" if self.sess.path else ""))
        self.set_tree.delete(*self.set_tree.get_children())
        for it in ps.items:
            s = it.source
            if it.kind == "effect":
                from .model import effect_target_label
                src_txt = f"{s.get('slot')} · btlefc {s.get('bank')}:{s.get('entry')}" + (
                    f" v{s.get('variant')}" if (s.get("variant") or -1) >= 0 else "")
                tgt_txt = f"btlefc_sp {effect_target_label(it)}"
            elif it.kind == "battle_ui":
                src_txt = f"Mobile jar + {s.get('slot')} · icon_all / btl_system + btlanm bank 6"
                tgt_txt = "sysimg0_0 + sysimg1_0 + sysanm.dat"
            elif it.kind == "weapons":
                src_txt = f"{s.get('slot')} · bip.dat#0 + btlanm bank 2"
                tgt_txt = "efcimg0_* + btlanm_sp 2:*" + (" + swings" if (it.options or {}).get("swings", True) else "")
            else:
                src_txt = f"{s.get('slot')} · {s.get('pack')} #{s.get('entry')} p{s.get('palette', 0)}"
                tgt_txt = target_stem(it) or f"{KINDS[it.kind][0]}(new)_{it.target.get('variant', 0)}"
            self.set_tree.insert("", "end", iid=it.id, values=(
                "✓" if it.enabled else "–", it.kind, src_txt, tgt_txt,
                it.target.get("mode", "replace"), it.note))

    def _select_in_set(self, iid):
        if self.set_tree.exists(iid):
            self.set_tree.selection_set(iid)
            self.set_tree.see(iid)

    def _selected(self):
        return [self.sess.portset.find(i) for i in self.set_tree.selection() if self.sess.portset.find(i)]

    def _edit_selected(self):
        sel = self._selected()
        if not sel:
            return
        it = sel[0]
        if it.kind not in dict(KIND_LABELS):
            self.msg.configure(text={"weapons": "weapon art is edited in the Weapon Ports view",
                                     "battle_ui": "the battle UI is edited in the UI Ports view"}.get(
                                         it.kind, "battle effects are edited in the Effect Ports view"))
            return
        self.tree.selection_remove(self.tree.selection())
        self.kind_var.set(dict(KIND_LABELS)[it.kind])
        self.editing = it.id
        self.update_btn.configure(state="normal")
        self._load_item(it)

    def _toggle_selected(self):
        for it in self._selected():
            it.enabled = not it.enabled
        self.sess.changed()

    def _duplicate_selected(self):
        for it in self._selected():
            d = copy.deepcopy(it)
            d.id = PortItem(it.kind, {}).id
            self.sess.portset.items.insert(self.sess.portset.items.index(it) + 1, d)
        self.sess.changed()

    def _move(self, delta):
        items = self.sess.portset.items
        for it in sorted(self._selected(), key=items.index, reverse=delta > 0):
            i = items.index(it)
            j = i + delta
            if 0 <= j < len(items):
                items[i], items[j] = items[j], items[i]
        sel = self.set_tree.selection()
        self.sess.changed()
        self.set_tree.selection_set(sel)

    def _remove_selected(self):
        sel = self._selected()
        if not sel:
            return
        for it in sel:
            self.sess.portset.items.remove(it)
            if it.id == self.editing:
                self.editing = None
                self.update_btn.configure(state="disabled")
        self.sess.changed()

    # ------------------------------------------------------------------ files
    def _rename(self):
        if self.name_var.get() != self.sess.portset.name:
            self.sess.portset.name = self.name_var.get()
            self.sess.changed()

    def _new(self):
        if self.sess.dirty and not messagebox.askyesno("Port set", "Discard the unsaved port set?"):
            return
        self.sess.new()

    def _open(self):
        p = filedialog.askopenfilename(filetypes=[("Port set", "*.json"), ("All", "*.*")])
        if p:
            try:
                self.sess.open(p)
            except Exception as e:
                messagebox.showerror("Open port set", str(e))

    def _save(self, ask=False):
        self._rename()
        path = self.sess.path
        if ask or not path:
            path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Port set", "*.json")],
                                                initialfile=(self.sess.portset.name or "port").replace(" ", "_") +
                                                ".json")
            if not path:
                return
        try:
            self.sess.save(path)
        except Exception as e:
            messagebox.showerror("Save port set", str(e))

    def _choose_obb(self):
        p = filedialog.askopenfilename(filetypes=[("Android OBB", "*.obb"), ("All", "*.*")])
        if p:
            self.sess.obb_override, self.sess.raw_override = p, None
            self.sess._data_changed()
            self._reload_assets()

    def _choose_raw(self):
        d = filedialog.askdirectory(title="Raw OBB extraction folder (raw_obb)")
        if d:
            self.sess.raw_override, self.sess.obb_override = d, None
            self.sess._data_changed()
            self._reload_assets()


class PortOutputTab(TabBase):
    LABEL = "Port Output"

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.sess = get_session(self.data)
        self.sess.add_listener(self._refresh)
        self._busy = False
        self._build()
        self._refresh()

    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=(8, 4))
        self.summary = ttk.Label(top, text="", font=("TkDefaultFont", 10, "bold"))
        self.summary.pack(side="left")
        ttk.Button(top, text="Check (convert, write nothing)", command=lambda: self._run(check_only=True)
                   ).pack(side="right")
        self.base_lbl = ttk.Label(self, text="", foreground="#666")
        self.base_lbl.pack(fill="x", padx=8)

        box = ttk.LabelFrame(self, text="Outputs")
        box.pack(fill="x", padx=8, pady=6)
        self.v = {}

        def path_row(r, key, label, kind, default=""):
            self.v[key + "_on"] = tk.BooleanVar(value=False)
            ttk.Checkbutton(box, text=label, variable=self.v[key + "_on"]).grid(row=r, column=0, sticky="w", padx=4)
            self.v[key] = tk.StringVar(value=default)
            ttk.Entry(box, textvariable=self.v[key], width=70).grid(row=r, column=1, sticky="ew", padx=2)
            ttk.Button(box, text="…", width=3, command=lambda: self._browse(key, kind)).grid(row=r, column=2)

        path_row(0, "android", "Android main.obb  →", "save_obb")
        ttk.Label(box, text="   base main.obb").grid(row=1, column=0, sticky="w", padx=4)
        self.v["base_obb"] = tk.StringVar()
        ttk.Entry(box, textvariable=self.v["base_obb"], width=70).grid(row=1, column=1, sticky="ew", padx=2)
        ttk.Button(box, text="…", width=3, command=lambda: self._browse("base_obb", "open_obb")).grid(row=1, column=2)
        path_row(2, "ffseraph", "FFSeraph folder  →", "dir")
        ttk.Label(box, text="   copy base folder").grid(row=3, column=0, sticky="w", padx=4)
        self.v["ffseraph_base"] = tk.StringVar(value=self.sess.proper_dir or "")
        ttk.Entry(box, textvariable=self.v["ffseraph_base"], width=70).grid(row=3, column=1, sticky="ew", padx=2)
        ttk.Button(box, text="…", width=3, command=lambda: self._browse("ffseraph_base", "dir")).grid(row=3, column=2)
        self.v["ffseraph_copy"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(box, text="copy the base folder (otherwise only the ported files)",
                        variable=self.v["ffseraph_copy"]).grid(row=4, column=1, sticky="w")
        path_row(5, "ffsmith", "FFSmith bundle  →", "dir")
        box.grid_columnconfigure(1, weight=1)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8)
        self.build_btn = ttk.Button(bar, text="Build", command=self._run)
        self.build_btn.pack(side="left")
        self.keep_going = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="write even if some items fail", variable=self.keep_going).pack(side="left",
                                                                                                padx=8)
        self.status = ttk.Label(bar, text="", foreground="#666")
        self.status.pack(side="left", padx=8)

        lf = ttk.LabelFrame(self, text="Log")
        lf.pack(fill="both", expand=True, padx=8, pady=6)
        self.log = tk.Text(lf, height=20, font=("Consolas", 9), wrap="none")
        ys = ttk.Scrollbar(lf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=ys.set)
        self.log.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")

    def on_data_change(self):
        if hasattr(self, "summary"):
            self.after_idle(self._refresh)

    def _refresh(self):
        ps = self.sess.portset
        n_on = sum(1 for i in ps.items if i.enabled)
        self.summary.configure(text=f"{ps.name}: {n_on} of {len(ps.items)} items enabled"
                                    + (f"  ({os.path.basename(self.sess.path)})" if self.sess.path else ""))
        try:
            self.base_lbl.configure(text=self.sess.describe_base())
            b = self.sess.base()
            if b.obb_path and not self.v["base_obb"].get():
                self.v["base_obb"].set(b.obb_path)
        except Exception as e:
            self.base_lbl.configure(text=f"Android base: {e}")

    def _browse(self, key, kind):
        if kind == "save_obb":
            p = filedialog.asksaveasfilename(defaultextension=".obb", filetypes=[("Android OBB", "*.obb")])
        elif kind == "open_obb":
            p = filedialog.askopenfilename(filetypes=[("Android OBB", "*.obb"), ("All", "*.*")])
        else:
            p = filedialog.askdirectory()
        if p:
            self.v[key].set(p)
            if key + "_on" in self.v:
                self.v[key + "_on"].set(True)

    def _say(self, line):
        self._q.put(("log", line))

    def _set_status(self, text):
        self._q.put(("status", text))

    def _poll(self):
        import queue
        try:
            while True:
                what, val = self._q.get_nowait()
                if what == "log":
                    self.log.insert("end", val + "\n")
                    self.log.see("end")
                elif what == "status":
                    self.status.configure(text=val)
                elif what == "done":
                    self._busy = False
                    self.build_btn.configure(state="normal")
                    self.status.configure(text="")
        except queue.Empty:
            pass
        if self._busy or not self._q.empty():
            self.after(100, self._poll)

    def _run(self, check_only=False):
        if self._busy:
            return
        jobs = {k: self.v[k].get() for k in ("android", "ffseraph", "ffsmith") if self.v[k + "_on"].get()}
        if not check_only and not jobs:
            messagebox.showinfo("Port Output", "Tick at least one output.")
            return
        if "android" in jobs and not self.v["base_obb"].get():
            messagebox.showerror("Port Output", "The Android output needs the base main.obb.")
            return
        self._busy = True
        self.build_btn.configure(state="disabled")
        self.log.delete("1.0", "end")
        opts = dict(base_obb=self.v["base_obb"].get(), ffseraph_base=self.v["ffseraph_base"].get(),
                    copy=self.v["ffseraph_copy"].get(), keep=self.keep_going.get())
        import queue
        self._q = queue.Queue()
        threading.Thread(target=self._work, args=(jobs, opts, check_only), daemon=True).start()
        self.after(100, self._poll)

    def _work(self, jobs, opts, check_only):
        from . import build as B
        try:
            self._set_status("converting…")
            base = self.sess.base()
            p = B.plan(self.sess.portset, self.sess.sources(), base, self.sess.ctx(), log=self._say)
            for line in p.report():
                self._say(line)
            if check_only:
                self._say(f"check done: {len(p.converted)} converted, {len(p.errors)} errors")
                return
            if p.errors and not opts["keep"]:
                self._say("errors above: nothing written")
                return
            if "android" in jobs:
                self._set_status("packing the OBB…")
                B.write_obb(p, opts["base_obb"], jobs["android"], log=self._say)
            if "ffseraph" in jobs:
                self._set_status("writing the FFSeraph folder…")
                B.write_ffseraph(p, jobs["ffseraph"], base_dir=opts["ffseraph_base"] if opts["copy"] else None,
                                 log=self._say)
            if "ffsmith" in jobs:
                self._set_status("baking FFSmith…")
                if base.proper is None:
                    raise RuntimeError("FFSmith needs extracted files (load the OBB or a proper_obb folder)")
                B.bake_ffsmith(p, base.proper, jobs["ffsmith"], log=self._say)
            self._say("done")
        except Exception as e:
            self._say(f"FAILED: {type(e).__name__}: {e}")
            self._say(traceback.format_exc())
        finally:
            self._q.put(("done", None))
