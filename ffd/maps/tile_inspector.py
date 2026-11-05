"""One reusable tile inspector shared by all three Maps presentations."""
from __future__ import annotations

from PIL import Image, ImageDraw

from ..gui_stub import tk, ttk, ScrolledText, ImageTk
from .cell_inspection import android_cell, mobile_cell, source_label


class LinkedTileInspector:
    def __init__(self, maps):
        self.maps = maps
        self.window = None
        self.selection = None
        self.result = None
        self._updating = False

    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            return
        self.window = tk.Toplevel(self.maps)
        self.window.title("Linked tile inspector")
        self.window.geometry("1050x720")
        self.window.minsize(820, 620)
        self.window.transient(self.maps.winfo_toplevel())
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.title = ttk.Label(self.window, text="Click a map cell to inspect it.", wraplength=1000)
        self.title.pack(fill="x", padx=12, pady=8)
        controls = ttk.Frame(self.window)
        controls.pack(fill="x", padx=12)
        ttk.Label(controls, text="Layer:").pack(side="left")
        self.layer = tk.StringVar(value="0")
        self.layer_combo = ttk.Combobox(controls, textvariable=self.layer, state="readonly", width=5)
        self.layer_combo.pack(side="left", padx=5)
        self.layer_combo.bind("<<ComboboxSelected>>", self._layer_changed)
        self.link_note = ttk.Label(self.window, text="", wraplength=1000)
        self.link_note.pack(fill="x", padx=12, pady=(5, 8))
        previews = ttk.Frame(self.window)
        previews.pack(fill="x", padx=12)
        self.canvases = {}
        self.preview_frames = {}
        for index, (key, label) in enumerate((("android", "Android original · selected layer"),
                ("mobile", "Mobile contributor"), ("replacement", "Mobile replacement · selected layer"))):
            frame = ttk.LabelFrame(previews, text=label)
            self.preview_frames[key] = frame
            frame.grid(row=0, column=index, sticky="nsew", padx=3)
            previews.columnconfigure(index, weight=1)
            canvas = tk.Canvas(frame, width=160, height=156, highlightthickness=0, background="#333333")
            canvas.pack(fill="x", padx=6, pady=6)
            self.canvases[key] = canvas
        self.source_var = tk.StringVar()
        self.source_combo = ttk.Combobox(self.window, textvariable=self.source_var, state="readonly")
        self.source_combo.pack(fill="x", padx=15, pady=8)
        self.source_combo.bind("<<ComboboxSelected>>", lambda _e: self._show_source())
        self.details = ScrolledText(self.window, height=12, wrap="word", font=("TkDefaultFont", 10))
        bottom = ttk.Frame(self.window)
        bottom.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.bottom = bottom
        self.details.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        ttk.Button(bottom, text="Copy details", command=self._copy).pack(side="left")
        self.legacy_button = ttk.Button(bottom, text="Tileset override tools…", command=self._legacy)
        self.legacy_button.pack(side="left", padx=8)
        ttk.Button(bottom, text="Close", command=self.close).pack(side="right")
        self.window.bind("<Configure>", self._resize)
        self.clear("Click a map cell. Transparent pixels are shown over a checkerboard.")

    def _resize(self, event):
        if event.widget is self.window:
            width = max(300, event.width - 24)
            self.title.configure(wraplength=width)
            self.link_note.configure(wraplength=width)

    def clear(self, message="Sources changed. Click a map cell again."):
        self.selection = self.result = None
        self._clear_markers()
        if self.window is not None and self.window.winfo_exists():
            self.title.configure(text=message)
            self.link_note.configure(text="")
            self.layer_combo.configure(values=[])
            self.source_combo.configure(values=[])
            self.source_var.set("")
            for key in self.canvases:
                self._draw(key, None)
            self._write("")

    def inspect(self, view, column, row, layer=None):
        key = view.selected_key()
        record = self.maps.catalogue.records.get(key)
        if record is None:
            return
        self.open()
        try:
            if layer is None:
                layer = self._default_layer(view, record, column, row)
            if view.mode == "mobile":
                visible = layer < len(view._layer_visible) and view._layer_visible[layer].get()
                result = mobile_cell(record, column, row, layer, self.maps.data, visible)
                peer = self._aligned_android(view, record, column, row, layer)
                if peer:
                    result["images"] = peer["images"]
                    result["lines"].extend(["", "Mobile preview is the clicked native tile; Android panes show the reviewed aligned cell.",
                                            "Verified aligned Android cell:"] + peer["lines"])
            else:
                result = android_cell(record, view._render_context, column, row, layer,
                                      self.maps.mobile_tile_provider(), self.maps.data.obb_files or {})
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            self.clear(f"Could not inspect this cell: {exc}")
            return
        self.selection = (view.mode, key, column, row, layer)
        self.result = result
        self.preview_frames["mobile"].configure(text="Native Mobile tile" if view.mode == "mobile" else "Mobile contributor")
        self.title.configure(text=f"{record.label}\nMap cell ({column}, {row}) · layer {layer}")
        self.layer_combo.configure(values=result["layers"])
        self.layer.set(str(layer))
        self.legacy_button.configure(state="disabled" if view.mode == "mobile" else "normal")
        for pane in ("android", "replacement"):
            self._draw(pane, result["images"].get(pane))
        self.source_combo.configure(values=[source_label(s["step"]) for s in result["sources"]])
        self.source_combo.current(0) if result["sources"] else self.source_var.set("No visible Mobile contributor")
        self._show_source()
        self._write("\n".join(result["lines"]))
        self._update_markers(view, record, column, row, layer)

    def _default_layer(self, view, record, col, row):
        if view.mode == "mobile":
            from ..mobile.maps import parse_map
            planes = parse_map(record.parsed["_raw_chunk"])["layers"]
        else:
            planes = view._render_context.get("parsed", record.parsed)["layers"]
        index = row * record.parsed["w"] + col
        for number in range(len(planes)-1, -1, -1):
            plane = planes[number]
            if not plane or index >= len(plane) or (number < len(view._layer_visible) and not view._layer_visible[number].get()):
                continue
            word = plane[index]
            if isinstance(word, tuple):
                if word[1] == 0 and word[2] == 0:
                    continue
            return number
        return 0

    def _aligned_android(self, view, record, col, row, layer):
        index = self.maps.index
        if index is None:
            return None
        android = self.maps.views[self.maps._last_android_mode]
        target = android.selected_key()
        target_layer = index.aligned_layer(record.key, target, layer)
        if target_layer is None:
            return None
        android.ensure_rendered()
        return android_cell(self.maps.catalogue.records[target], android._render_context,
            col, row, target_layer, self.maps.mobile_tile_provider(), self.maps.data.obb_files or {})

    def _update_markers(self, view, record, col, row, layer):
        self._clear_markers()
        linked = False
        for other in self.maps.views.values():
            target = other.selected_key()
            same = target == record.key
            aligned = (self.maps.index.aligned_layer(record.key, target, layer)
                       if self.maps.index is not None else None)
            if other is view or same or aligned is not None:
                other._inspection_marker = (target, col, row, layer if same or other is view else aligned)
                other._draw_cell_marker()
                if other.mode == "mobile" and view.mode != "mobile" or other.mode != "mobile" and view.mode == "mobile":
                    linked = True
        self.link_note.configure(text=("Same coordinates linked only on the independently reviewed layer."
            if linked else "Native Mobile cell only; Android coordinate/layer alignment is not independently verified."
            if view.mode == "mobile" else "Android presentations share exact coordinates. Mobile map-cell alignment is not verified here; donor tiles above come from the conversion trace."))

    def active_view_changed(self, view):
        if self.selection is None or self._updating:
            return
        mode, key, col, row, layer = self.selection
        target = view.selected_key()
        aligned = self.maps.index.aligned_layer(key, target, layer) if self.maps.index else None
        if target == key or aligned is not None:
            self._updating = True
            try:
                self.inspect(view, col, row, layer if target == key else aligned)
            finally:
                self._updating = False
        else:
            self.link_note.configure(text="No verified cell alignment to this view. Inspector remains on the last clicked cell; click here to inspect a native cell.")

    def _clear_markers(self):
        for view in self.maps.views.values():
            view._inspection_marker = None
            view.viewer.canvas.delete("linked-inspection-cell")

    def _layer_changed(self, _event=None):
        if self.selection:
            mode, key, col, row, _layer = self.selection
            if self.maps.views[mode].selected_key() != key:
                self.clear("The displayed map changed. Click a cell again before changing its layer.")
                return
            self.inspect(self.maps.views[mode], col, row, int(self.layer.get()))

    def _draw(self, pane, image):
        canvas = self.canvases[pane]
        canvas.delete("all")
        if image is None:
            canvas._inspection_photo = None
            canvas.create_text(80, 75, text="No tile", fill="#dddddd")
            return
        scale = max(1, min(8, 128 // max(image.size)))
        enlarged = image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
        checker = Image.new("RGBA", enlarged.size, (210, 210, 210, 255))
        draw = ImageDraw.Draw(checker)
        for y in range(0, checker.height, 8):
            for x in range(0, checker.width, 8):
                if (x//8 + y//8) % 2:
                    draw.rectangle((x, y, x+7, y+7), fill=(160, 160, 160, 255))
        checker.alpha_composite(enlarged)
        photo = ImageTk.PhotoImage(checker)
        # Keep one photo per pane so contributor switching does not retain old images.
        canvas._inspection_photo = photo
        canvas.create_image(12, 10, image=photo, anchor="nw")

    def _show_source(self):
        index = self.source_combo.current()
        sources = self.result["sources"] if self.result else []
        self._draw("mobile", sources[index]["image"] if 0 <= index < len(sources) else None)

    def _write(self, text):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def _copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.title.cget("text") + "\n" + self.details.get("1.0", "end-1c"))

    def _legacy(self):
        if not self.selection:
            return
        mode, key, col, row, layer = self.selection
        view = self.maps.views[mode]
        if mode == "mobile" or not view._current_parsed or view.selected_key() != key:
            return
        if not 0 <= layer < len(view._current_parsed["layers"]):
            return
        plane = view._current_parsed["layers"][layer]
        index = row * view._current_parsed["w"] + col
        if index < len(plane):
            mc, hb, tile = plane[index]
            view._show_tile_inspector(col, row, index, [(layer, mc, hb, tile, hb)])

    def close(self):
        self._clear_markers()
        self.selection = self.result = None
        if self.window is not None:
            self.window.destroy()
            self.window = None
