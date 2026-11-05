"""Modeless seam and map-conditioned donor review; all changes stay read-only."""
import json
import queue
import threading
from types import SimpleNamespace

from PIL import Image, ImageDraw

from ..gui_stub import tk, ttk, ScrolledText, filedialog, messagebox, ImageTk
from .seam_analysis import discover_alignments, analyze_pair
from .cell_inspection import source_label


class SeamChecker:
    def __init__(self, maps):
        self.maps, self.window = maps, None
        self.token, self.poll_job = 0, None
        self.pairs, self.visible, self.report, self.assets = [], [], None, {}
        self.selection = None
        self.pending_pair = None

    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            active = self.maps.active_view()
            if (active.selected_key() if active else None) != getattr(self,"filter_key",None):
                self._filter()
            return
        self.window = win = tk.Toplevel(self.maps)
        win.title("Map seam checker and tile correspondences")
        win.geometry("1250x920")
        win.minsize(980, 780)
        win.transient(self.maps.winfo_toplevel())
        win.protocol("WM_DELETE_WINDOW", self.close)
        controls = ttk.Frame(win)
        controls.pack(fill="x", padx=12, pady=8)
        self.scope = tk.StringVar(value="Current map")
        ttk.Combobox(controls, textvariable=self.scope, state="readonly", width=18,
                     values=("Current map", "All matching maps")).pack(side="left")
        self.scope.trace_add("write", lambda *_: self._filter())
        self.partial = tk.BooleanVar(value=True)
        ttk.Checkbutton(controls, text="Include layer-only matches", variable=self.partial,
                        command=self._filter).pack(side="left", padx=8)
        ttk.Button(controls, text="Find matching layouts", command=self.scan).pack(side="left")
        from .reconstruction_review import open_combined_review
        ttk.Button(controls, text="Combine exported reviews…", command=lambda:open_combined_review(self)).pack(side="left",padx=8)
        self.status = ttk.Label(win, text="", wraplength=1180)
        self.status.pack(fill="x", padx=12)
        holder = ttk.Frame(win)
        holder.pack(fill="x", padx=12, pady=6)
        self.pair_tree = self._tree(holder, (("android", "Android map", 350), ("mobile", "Mobile source map", 350),
            ("size", "Dimensions", 85), ("layers", "Mobile → Android layer", 150), ("evidence", "Alignment evidence", 250)), height=5)
        self.pair_tree.bind("<<TreeviewSelect>>", lambda _e: self._pair_changed())
        row = ttk.Frame(win)
        row.pack(fill="x", padx=12, pady=4)
        ttk.Label(row, text="Minimum extra edge contrast (points):").pack(side="left")
        self.threshold = tk.StringVar(value="8")
        ttk.Spinbox(row, from_=0, to=100, textvariable=self.threshold, width=5).pack(side="left", padx=5)
        self.animations = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Include animated tiles (static preview)", variable=self.animations).pack(side="left", padx=8)
        self.interior_only=tk.BooleanVar(value=False)
        ttk.Checkbutton(row,text="Interior differences only",variable=self.interior_only,
                        command=self._populate_mappings).pack(side="left",padx=4)
        self.analyze_button = ttk.Button(row, text="Analyze selected pair", command=self.analyze)
        self.analyze_button.pack(side="right")
        # Reserve lower controls before expanding results, so they remain usable.
        bottom = ttk.Frame(win)
        self.bottom = bottom
        bottom.pack(side="bottom", fill="x", padx=12, pady=10)
        ttk.Button(bottom, text="Locate / next occurrence", command=self.locate).pack(side="left")
        ttk.Button(bottom, text="Inspect port tile", command=self.inspect).pack(side="left", padx=6)
        ttk.Button(bottom, text="Copy details", command=self.copy).pack(side="left", padx=6)
        ttk.Button(bottom, text="Export report…", command=self.export).pack(side="right")
        ttk.Button(bottom, text="Close", command=self.close).pack(side="right", padx=8)
        self.notebook = ttk.Notebook(win)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=5)
        seam_frame, mapping_frame = ttk.Frame(self.notebook), ttk.Frame(self.notebook)
        self.notebook.add(seam_frame, text="Suspected seams")
        self.notebook.add(mapping_frame, text="Tile correspondences / donor origins")
        self.seam_tree = self._tree(seam_frame, (("edge", "Boundary", 120), ("extra", "Extra contrast", 110),
            ("uses", "Occurrences", 90), ("source", "Native Mobile cells", 340), ("target", "Android cells", 230)), height=7)
        self.mapping_tree = self._tree(mapping_frame, (("source", "Native Mobile source", 400),
            ("target", "Android destination", 220), ("uses", "Uses", 65), ("status", "Current port / review", 350)), height=7)
        self.seam_tree.bind("<<TreeviewSelect>>", lambda _e: self.select("seam"))
        self.mapping_tree.bind("<<TreeviewSelect>>", lambda _e: self.select("mapping"))
        preview = ttk.Frame(win)
        preview.pack(fill="x", padx=12)
        self.canvases = {}
        for i, (key, title) in enumerate((("mobile", "Native Mobile · selected map"),
                ("android", "Android original"), ("port", "Current Mobile port"))):
            frame = ttk.LabelFrame(preview, text=title)
            frame.grid(row=0, column=i, sticky="nsew", padx=3)
            preview.columnconfigure(i, weight=1)
            canvas = tk.Canvas(frame, height=136, width=240, bg="#303030", highlightthickness=0)
            canvas.pack(fill="x", padx=4, pady=4)
            self.canvases[key] = canvas
        self.details = ScrolledText(win, height=7, wrap="word")
        self.details.pack(fill="x", padx=12, pady=6)
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self._tab_changed())
        self.scan()
        return win

    @staticmethod
    def _tree(parent, columns, height):
        tree = ttk.Treeview(parent, columns=[c[0] for c in columns], show="headings", height=height, selectmode="browse")
        for name, title, width in columns:
            tree.heading(name, text=title)
            tree.column(name, width=width, minwidth=55)
        sy = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        sx = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        return tree

    def _run(self, work, finish):
        self.token += 1
        token, generation = self.token, self.maps._generation
        results = queue.SimpleQueue()
        def worker():
            try:
                results.put((work(), None))
            except Exception as exc:
                results.put((None, str(exc)))
        threading.Thread(target=worker, daemon=True, name="map-seam-review").start()
        if self.poll_job:
            self.maps.after_cancel(self.poll_job)
        def poll():
            self.poll_job = None
            if token != self.token or generation != self.maps._generation or self.window is None:
                return
            try:
                result, error = results.get_nowait()
            except queue.Empty:
                self.poll_job = self.maps.after(60, poll)
                return
            self.analyze_button.configure(state="normal")
            if error:
                self.status.configure(text=error)
            else:
                finish(result)
        self.poll_job = self.maps.after(60, poll)

    def scan(self):
        self.pending_pair = None
        self._clear_result()
        self.status.configure(text="Finding equal dimensions and repeated tile layouts. Candidate matches remain unconfirmed.")
        catalogue, index = self.maps.catalogue, self.maps.index
        self.analyze_button.configure(state="disabled")
        def finish(result):
            self.pairs, warnings = result
            self._filter()
            self.status.configure(text=f"{len(self.pairs)} layer pairings found; {len(warnings)} unreadable maps. "
                "Choose a pair explicitly. Equal repetition supports coordinate comparison, not historical identity. "
                "Independently reviewed pairs retain their limited layer alignment.")
        self._run(lambda: discover_alignments(catalogue, index), finish)

    def _filter(self):
        if self.pending_pair:
            self.token += 1
            self.pending_pair = None
            self.analyze_button.configure(state="normal")
        self._clear_result()
        self.pair_tree.delete(*self.pair_tree.get_children())
        active = self.maps.active_view()
        key = active.selected_key() if active else None
        self.filter_key = key
        self.visible = [p for p in self.pairs if (self.scope.get() != "Current map" or key in (p["mobile"], p["android"]))
                        and (self.partial.get() or p["evidence"] != "exact layer repetition")]
        for i, pair in enumerate(self.visible):
            parsed = self.maps.catalogue.records[pair["mobile"]].parsed
            self.pair_tree.insert("", "end", iid=str(i), values=(pair["android"], pair["mobile"],
                f"{parsed['w']}×{parsed['h']}", f"{pair['mobile_layer']} → {pair['android_layer']}",
                pair["evidence"]+" · events "+pair.get("event_evidence","unavailable")))

    def _pair_changed(self):
        selected = self.pair_tree.selection()
        if selected and self.pending_pair and self.visible[int(selected[0])] != self.pending_pair:
            self.token += 1
            self.pending_pair = None
            self._clear_result()
            self.analyze_button.configure(state="normal")
            self.status.configure(text="Pair changed. Analyze the selected pair.")
        # An older result remains visible only until a different pair is picked.
        if self.report:
            selected = self.pair_tree.selection()
            if selected:
                pair = self.visible[int(selected[0])]
                if any(pair[key] != self.report[key] for key in ("mobile", "android", "mobile_layer", "android_layer")):
                    self._clear_result()

    def analyze(self):
        selected = self.pair_tree.selection()
        if not selected:
            self.status.configure(text="Select a map/layer pair first. Use All matching maps if the current map has none.")
            return
        try:
            threshold = float(self.threshold.get()) / 100
            if not 0 <= threshold <= 1:
                raise ValueError()
        except ValueError:
            self.status.configure(text="Enter an extra contrast threshold between 0 and 100 points.")
            return
        pair = dict(self.visible[int(selected[0])])
        self.pending_pair = pair
        mobile, android = (self.maps.catalogue.records[pair[k]] for k in ("mobile", "android"))
        view = self.maps.views["android_mobile_ts"]
        view.select_key(android.key, render=True)
        view.ensure_rendered()
        context = dict(view._render_context)
        data = SimpleNamespace(sp_slots=dict(self.maps.data.sp_slots), sp_paths=dict(self.maps.data.sp_paths),
                               obb_files=dict(self.maps.data.obb_files or {}))
        provider = self.maps.mobile_tile_provider()
        self.provider_snapshot = provider
        self._clear_result()
        self.analyze_button.configure(state="disabled")
        self.status.configure(text="Comparing native Mobile, native Android and current port edges; collecting donor origins…")
        include = self.animations.get()
        self._run(lambda: analyze_pair(mobile, android, pair["mobile_layer"], pair["android_layer"], context,
            provider, data, reviewed=pair["reviewed"], threshold=threshold, include_animated=include,
            event_evidence=pair.get("event_evidence","unavailable")), self._display)

    @staticmethod
    def source_name(group):
        s = group["source"]
        return f"{s.get('chapter')} · cpk{s.get('cpk_entry')} palette {s.get('palette', 0)} · {tuple(group['source_cell'])}"

    @staticmethod
    def target_name(group):
        return f"mc{group['target'][0]}_{group['target'][1]} · {tuple(group['target_cell'])}"

    def _display(self, result):
        self.pending_pair = None
        self.report, self.assets = result
        self.occurrence = 0
        groups, seams = self.report["correspondences"], self.report["seams"]
        for i, seam in enumerate(seams):
            self.seam_tree.insert("", "end", iid=str(i), values=(seam["direction"], f"{seam['excess']*100:.1f} pts",
                len(seam["positions"]), " → ".join(self.source_name(groups[j]) for j in (seam["left"], seam["right"])),
                " → ".join(self.target_name(groups[j]) for j in (seam["left"], seam["right"]))))
        self._populate_mappings()
        total = sum(len(s["positions"]) for s in seams)
        self.status.configure(text=f"{len(seams)} suspected boundary patterns ({total} occurrences); {len(groups)} tile correspondences. "
            f"{self.report['alignment']} · events {self.report.get('event_evidence','unavailable')}. "
            "Review suggestions are not applied. Interior and edge scores need visual review.")

    def _populate_mappings(self):
        if not self.report:return
        if self.selection and self.selection[0]=="mapping":
            self.selection=None
            self.details.delete("1.0","end")
            for canvas in self.canvases.values():
                canvas.delete("all");canvas._seam_photo=None
        self.mapping_tree.delete(*self.mapping_tree.get_children())
        for i, group in enumerate(self.report["correspondences"]):
            structure=group.get("tile_structure",{})
            if self.interior_only.get() and not structure.get("review"):continue
            status = group["status"] + (" · CONFLICT" if group["conflict"] else "")
            if structure.get("review"):status+=" · interior differs"
            if group["animated"]:
                status += " · animated"
            elif group["animation_unknown"]:
                status += " · animation unknown"
            self.mapping_tree.insert("", "end", iid=str(i), values=(self.source_name(group), self.target_name(group),
                len(group["positions"]), status))

    def _tab_changed(self):
        self.selection = None

    def select(self, kind):
        if not self.report:
            return
        tree = self.seam_tree if kind == "seam" else self.mapping_tree
        selected = tree.selection()
        if not selected:
            return
        self.selection, self.occurrence = (kind, int(selected[0])), 0
        rows = self.report["correspondences"]
        if kind == "seam":
            seam = self.report["seams"][self.selection[1]]
            ids, direction = [seam["left"], seam["right"]], seam["direction"]
            text = [seam["reason"], f"Direction: {direction} · {len(seam['positions'])} occurrences",
                "Edge contrast: " + ", ".join(f"{k} {v*100:.1f}%" for k, v in seam["scores"].items()),
                f"Excess: {seam['excess']*100:.1f} points · animation metadata unknown: {seam['animation_unknown']}"]
        else:
            ids, direction, text = [self.selection[1]], "right", []
        text += [f"Alignment: {self.report['alignment']} · events {self.report.get('event_evidence','unavailable')}", f"Mobile map: {self.report['mobile']}",
                 f"Android map: {self.report['android']}"]
        for number in ids:
            row = rows[number]
            text += ["", "Native Mobile: " + self.source_name(row), "Destination: " + self.target_name(row),
                f"Current port: {row['status']} · conflicting source witnesses: {row['conflict']}",
                f"Map coordinates (first 8): {row['positions'][:8]}",
                f"Android baseline sheet: {row['android_reference_target']} (before temporary view overrides)",
                f"Native palette fallback: {row['source'].get('palette_fallback', False)} · Android reference variant: {row['android_reference_variant']}"]
            if row.get("tile_structure"):
                quality=row["tile_structure"]
                text += ["Interior comparison: "+quality["classification"]]
                if "alpha_difference" in quality:
                    text += [f"Alpha difference: {quality['alpha_difference']*100:.1f} points · "
                             f"interior color-boundary difference: {quality['color_boundary_difference']*100:.1f} points · "
                             f"palette-partition disagreement: {quality['color_partition_difference']*100:.1f} points"]
            provenance = row["provenance"]
            if provenance:
                text += ["Current contributors:"]
                for step in provenance["contributors"]:
                    text.append(source_label(step) if step["source"].get("platform") == "mobile" else
                        f"{step['action']}: Android mc{step['source'].get('mc_id')}_{step['source'].get('variant')} · {step['cell']}")
                text += provenance["warnings"] + ["Color adaptation: " + provenance["adaptation"]]
        self.details.delete("1.0", "end")
        self.details.insert("1.0", "\n".join(text))
        for key, canvas in self.canvases.items():
            self._draw(canvas, [self.assets[i][key] for i in ids], direction)

    def _draw(self, canvas, images, direction):
        canvas.delete("all")
        if any(im is None for im in images):
            canvas.create_text(120, 60, text="Tile unavailable", fill="white")
            canvas._seam_photo = None
            return
        vertical = direction == "down" and len(images) == 2
        size = (32, 32*len(images)) if vertical else (32*len(images), 32)
        joined = Image.new("RGBA", size)
        for i, im in enumerate(images):
            joined.paste(im.convert("RGBA").resize((32, 32), Image.Resampling.NEAREST), (0, i*32) if vertical else (i*32, 0))
        enlarged = joined.resize((size[0]*2, size[1]*2), Image.Resampling.NEAREST)
        bg = Image.new("RGBA", enlarged.size, "#cccccc")
        draw = ImageDraw.Draw(bg)
        for y in range(0, bg.height, 8):
            for x in range(0, bg.width, 8):
                if (x//8+y//8) % 2:
                    draw.rectangle((x,y,x+7,y+7), fill="#999999")
        bg.alpha_composite(enlarged)
        if len(images) == 2:
            draw = ImageDraw.Draw(bg)
            draw.line((0,64,bg.width,64) if vertical else (64,0,64,bg.height), fill="#ff38df", width=1)
        canvas._seam_photo = ImageTk.PhotoImage(bg)
        canvas.create_image(max(0,(canvas.winfo_width()-bg.width)//2), 2, anchor="nw", image=canvas._seam_photo)

    def _selected_position(self):
        if not self.report or not self.selection:
            return None
        kind, number = self.selection
        row = self.report["seams" if kind == "seam" else "correspondences"][number]
        return row["positions"][self.occurrence % len(row["positions"])]

    def _current(self):
        if not self.report:
            return False
        records = self.maps.catalogue.records
        valid = all(records.get(self.report[k]) and records[self.report[k]].raw_hash == self.report[k+"_sha256"] for k in ("mobile", "android"))
        valid = valid and self.maps.mobile_tile_provider() is self.provider_snapshot
        view = self.maps.views["android_mobile_ts"]
        if valid and view.selected_key() == self.report["android"]:
            context = view._render_context
            layer = self.report["android_layer"]
            planes = context.get("parsed", {}).get("layers", [])
            valid = context.get("map_key") == self.report["android"] and layer < len(planes) and bool(planes[layer])
            if valid:
                w = self.report["dimensions"][0]
                for group in self.report["correspondences"]:
                    x,y = group["positions"][0]
                    if y*w+x >= len(planes[layer]):
                        valid = False
                        break
                    mc,hb,tile = planes[layer][y*w+x]
                    requested = context["resolve_cell"](mc,hb)
                    target = context.get("overrides",{}).get(requested,requested)
                    if list(target) != group["target"] or tile != group["target_tile"]:
                        valid = False
                        break
        if not valid:
            self.invalidate()
        return valid

    def locate(self):
        position = self._selected_position()
        if position is None or not self._current():
            return
        view = self.maps.views["android_mobile_ts"]
        self.maps.notebook.select(view)
        view.select_key(self.report["android"], render=True)
        if not self._current():
            return
        col, row = position
        kind, number = self.selection
        seam = self.report["seams"][number] if kind == "seam" else None
        view._seam_marker = (self.report["android"], col, row, seam["direction"]) if seam else None
        view._inspection_marker = (self.report["android"], col, row, self.report["android_layer"])
        view._draw_cell_marker()
        image, canvas = view.viewer._img, view.viewer.canvas
        if image:
            scale = view._render_context.get("tile_size",32)*max(1,int(view.viewer._zoom))
            canvas.xview_moveto(max(0,(col*scale-canvas.winfo_width()/2)/(image.width*view.viewer._zoom)))
            canvas.yview_moveto(max(0,(row*scale-canvas.winfo_height()/2)/(image.height*view.viewer._zoom)))
        self.occurrence += 1
        return True

    def inspect(self):
        position = self._selected_position()
        if position is not None and self._current():
            layer = self.report["android_layer"]
            if self.locate():
                self.maps.inspector.inspect(self.maps.views["android_mobile_ts"], *position, layer)

    def copy(self):
        if self.report:
            self.window.clipboard_clear()
            self.window.clipboard_append(self.details.get("1.0", "end-1c"))

    def export(self):
        if not self._current():
            return
        path = filedialog.asksaveasfilename(parent=self.window, title="Export seam and donor review",
            defaultextension=".json", filetypes=[("JSON review", "*.json")])
        if path:
            from pathlib import Path
            try:
                Path(path).write_text(json.dumps(self.report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
            except OSError as exc:
                messagebox.showerror("Export failed", str(exc), parent=self.window)

    def _clear_result(self):
        self.report, self.assets, self.selection = None, {}, None
        if self.window is not None:
            for tree in (self.seam_tree, self.mapping_tree):
                tree.delete(*tree.get_children())
            self.details.delete("1.0", "end")
            for canvas in self.canvases.values():
                canvas.delete("all")
                canvas._seam_photo = None

    def invalidate(self):
        self.token += 1
        self.pairs, self.visible = [], []
        self.pending_pair = None
        for view in self.maps.views.values():
            view._seam_marker = None
            view.viewer.canvas.delete("seam-review-edge")
        self._clear_result()
        if self.window is not None:
            self.pair_tree.delete(*self.pair_tree.get_children())
            self.status.configure(text="Sources or recipes changed. Find matching layouts again before analyzing.")
            self.analyze_button.configure(state="normal")

    def close(self):
        self.token += 1
        if self.poll_job:
            self.maps.after_cancel(self.poll_job)
            self.poll_job = None
        if self.window is not None:
            self.window.destroy()
        self.window = None
        self.report, self.assets = None, {}
        for view in self.maps.views.values():
            view._seam_marker = None
            view.viewer.canvas.delete("seam-review-edge")
