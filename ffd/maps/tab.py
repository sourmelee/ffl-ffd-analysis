"""Three linked Maps presentations over the existing native map renderers.

MapView owns independent display state. MapTab coordinates exact Android keys
and source-bound, explicitly chosen or independently reviewed Mobile links.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from ..gui_stub import (
    tk, ttk, messagebox, ScrolledText, ImageTk,
)
from ..maps.mobile import (
    scan_mobile_mpk_chunks, parse_mpkh_index,
)
from ..maps.android import (
    parse_android_map_engine, parse_android_map_chunk,
)
from ..maps.mc_overrides import (
    map_key, lookup_primary_mc,
)
from ..tilesets.parser import (
    parse_mpk_index_mobile, flat_pack_index,
    MobileTilesetResolver,
)
from ..gui_core.image_panel import ImagePanel
from ..files_io.extract_tab import ExtractTab
from ..gui_core.base   import TabBase



# ============================================================================
# TAB — MAPS (mobile + Android)
# ============================================================================

class MapImagePanel(ImagePanel):
    def _render(self):
        super()._render()
        if hasattr(self, "on_render"):
            self.on_render()


class MapView(TabBase):
    """
    Map browser. The renderer is shared with ExtractTab — for the GUI we
    render lazily on selection.
    """

    LABEL = "Maps"

    def __init__(self, parent, coordinator, mode):
        # The container owns the single data listener for all three views.
        ttk.Frame.__init__(self, parent)
        self.data = coordinator.data
        self.coordinator = coordinator
        self.mode = mode
        self._extract_helper = None
        self._mob_tiles = self._and_tiles = None
        self._mob_maps, self._and_maps, self._records = [], [], []
        self._visible_indices = []
        self._last_rendered_key = None
        self._selection_key = None
        self._pending_render = False
        self._inspection_marker = None
        self._seam_marker = None
        self._render_context = {}
        self._gap_groups = []
        self._build()

    def _build(self):
        top = ttk.Frame(self); top.pack(fill="x", padx=8, pady=4)
        self.src = tk.StringVar(value=self.mode)
        ttk.Label(top, text="Native Mobile maps" if self.mode == "mobile" else
                  "Android geometry · Mobile artwork" if self.mode == "android_mobile_ts" else
                  "Native Android maps").pack(side="left", padx=(0, 12))
        if self.mode != "mobile":
            ttk.Button(top, text="Obb inventory...",
                       command=self._show_obb_inventory).pack(side="left", padx=8)
            ttk.Button(top, text="Chunk hex...",
                       command=self._show_chunk_hex).pack(side="left", padx=2)
        if self.mode == "android_mobile_ts":
            review = ttk.Frame(self)
            review.pack(fill="x", padx=8, pady=(0, 3))
            self._gap_highlight = tk.BooleanVar(value=True)
            self._gap_android = tk.BooleanVar(value=False)
            ttk.Checkbutton(review, text="Highlight gap candidates", variable=self._gap_highlight,
                            command=self._draw_cell_marker).pack(side="left")
            ttk.Checkbutton(review, text="Mark Android-derived cells", variable=self._gap_android,
                            command=self._draw_cell_marker).pack(side="left", padx=8)
            from .gap_review import open_review
            ttk.Button(review, text="Review used tiles...", command=lambda: open_review(self)).pack(side="left")
            self._gap_status = ttk.Label(self, text="Gap review follows the visible layers.", wraplength=1000)
            self._gap_status.pack(fill="x", padx=10)

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=4)

        # Left: list of maps
        leftf = ttk.Frame(body); body.add(leftf, weight=1)
        ttk.Label(leftf, text="Search maps (ID, chapter, name or dimensions):").pack(anchor="w")
        self._search_var = tk.StringVar()
        self._search = ttk.Entry(leftf, textvariable=self._search_var)
        self._search.pack(fill="x", pady=(2, 4))
        self._search_var.trace_add("write", lambda *_: self._filter_list())
        list_holder = ttk.Frame(leftf); list_holder.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(list_holder, exportselection=False,
                                  font=("TkDefaultFont", 9))
        sb = ttk.Scrollbar(list_holder, orient="vertical",
                           command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        # Right: image viewer + info + tileset picker
        rightf = ttk.Frame(body); body.add(rightf, weight=4)

        self.viewer = MapImagePanel(rightf)
        self.viewer.on_render = self._draw_cell_marker
        self.viewer.pack(fill="both", expand=True)

        # Bind click on the viewer canvas for tile inspection (Android only)
        self.viewer.canvas.bind("<Button-1>", self._on_tile_click)
        self.viewer.canvas.bind("<Double-Button-1>", self._on_tile_click)

        # Wrapping status label below the image
        self.warn = ttk.Label(rightf, text="", foreground="#a40",
                              justify="left", wraplength=800, anchor="w")
        self.warn.pack(fill="x", padx=4, pady=(2, 0))
        rightf.bind("<Configure>",
                    lambda e: self.warn.configure(wraplength=max(200, e.width - 16)))

        # Hint label
        ttk.Label(rightf,
                  text=("Switch tabs to compare a linked map." if self.mode == "mobile" else
                        "Tip: click any tile in the map to inspect it"),
                  foreground="#666").pack(anchor="w", padx=4)

        # Layer toggles + decoder mode (Android only diagnostics)
        diag_row = ttk.Frame(rightf)
        diag_row.pack(fill="x", padx=4, pady=(4, 0))
        ttk.Label(diag_row, text="Show layers:",
                  font=("TkDefaultFont", 9, "bold")).pack(side="left")
        self._layer_visible = [tk.BooleanVar(value=True) for _ in range(2)]
        self._layer_controls = ttk.Frame(diag_row)
        self._layer_controls.pack(side="left")
        self._layer_buttons = []
        for i, var in enumerate(self._layer_visible):
            button = ttk.Checkbutton(self._layer_controls, text=f"Layer {i}",
                                     variable=var, command=self._on_layer_toggle)
            button.pack(side="left", padx=4)
            self._layer_buttons.append(button)

        self._advanced = ttk.Frame(rightf)
        self._show_advanced = tk.BooleanVar(value=False)
        if self.mode != "mobile":
            ttk.Checkbutton(diag_row, text="Diagnostics / tileset overrides",
                            variable=self._show_advanced,
                            command=lambda: self._advanced.pack(fill="x") if self._show_advanced.get()
                            else self._advanced.pack_forget()).pack(side="right")
        self._force_layers = tk.StringVar(value="auto")
        force_row = ttk.Frame(self._advanced)
        force_row.pack(fill="x")
        ttk.Label(force_row, text="Layer count:").pack(side="left", padx=4)
        for value in ("auto", "1", "2"):
            ttk.Radiobutton(force_row, text=value, variable=self._force_layers,
                            value=value, command=self._on_layer_toggle).pack(side="left")
        diag_row2 = ttk.Frame(self._advanced)
        diag_row2.pack(fill="x", padx=4, pady=(2, 0))
        ttk.Label(diag_row2, text="Routing (legacy):",
                  font=("TkDefaultFont", 9, "bold")).pack(side="left")
        self._routing_mode = tk.StringVar(value="direct")
        for label, val in [
                ("Direct (no routing)", "direct"),
                ("lb≥192 → secondary", "high_half"),
                ("lb≥128 → secondary", "high_half_128"),
                ("lb≥64 → secondary",  "high_half_64"),
        ]:
            ttk.Radiobutton(diag_row2, text=label, variable=self._routing_mode,
                            value=val,
                            command=self._on_layer_toggle).pack(side="left", padx=2)

        sec_row = ttk.Frame(self._advanced)
        sec_row.pack(fill="x", padx=4, pady=(2, 0))
        ttk.Label(sec_row,
                  text="Secondary tileset (used when routing rule triggers):").pack(side="left")
        self._secondary_var = tk.StringVar(value="mc1_0")
        self._secondary_combo = ttk.Combobox(
            sec_row, textvariable=self._secondary_var,
            values=[], state="readonly", width=14)
        self._secondary_combo.pack(side="left", padx=4)
        self._secondary_combo.bind("<<ComboboxSelected>>",
                                   lambda e: self._on_layer_toggle())

        # Android tileset picker panel
        self._override_frame = ttk.LabelFrame(
            self._advanced, text="Android tileset variants (pick replacement from dropdowns, then Apply)")
        self._override_frame.pack(fill="x", padx=4, pady=(4, 4))

        # Column headers
        hdr_row = ttk.Frame(self._override_frame)
        hdr_row.pack(fill="x", padx=4, pady=(2, 0))
        for txt, w in [("High byte", 9), ("Current file", 16),
                        ("Override to", 22), ("Status", 8)]:
            ttk.Label(hdr_row, text=txt, width=w, anchor="w",
                      font=("TkDefaultFont", 9, "bold")).pack(side="left")

        # Scrollable rows
        rows_outer = ttk.Frame(self._override_frame)
        rows_outer.pack(fill="x", padx=4, pady=2)
        self._ov_canvas = tk.Canvas(rows_outer, height=120, highlightthickness=0)
        self._ov_canvas.pack(side="left", fill="both", expand=True)
        vsb = ttk.Scrollbar(rows_outer, orient="vertical",
                            command=self._ov_canvas.yview)
        vsb.pack(side="right", fill="y")
        self._ov_canvas.configure(yscrollcommand=vsb.set)
        self._ov_inner = ttk.Frame(self._ov_canvas)
        self._ov_canvas.create_window(0, 0, anchor="nw", window=self._ov_inner)
        self._ov_inner.bind("<Configure>",
            lambda e: self._ov_canvas.configure(
                scrollregion=self._ov_canvas.bbox("all")))

        btn_row = ttk.Frame(self._override_frame)
        btn_row.pack(fill="x", padx=4, pady=(2, 4))
        ttk.Button(btn_row, text="Apply overrides",
                   command=self._apply_override).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Clear all",
                   command=self._clear_override).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Reload overrides ↻",
                   command=self._reload_overrides).pack(side="left", padx=2)

        # Internal state
        self._ts_override = {}
        self._ov_row_vars = {}
        self._ov_available = []
        self._current_parsed = None      # for click inspector
        self._current_render_tile_size = 32  # px per tile in rendered image
        self._current_map_id = None

    def on_data_change(self):
        self._mob_tiles = None
        self._and_tiles = None
        self._mob_resolvers = {}
        self._render_context = {}
        self._gap_groups = []
        self._seam_marker = None
        self.refresh_list()

    def _reload_overrides(self):
        """Re-read the override files (routing + custom palettes/builds) from
        disk, drop every cached tileset/inverse map, and re-render the current
        map -- so overrides created during THIS session (e.g. a 'Save tileset
        build' in SpriteConverter) take effect without restarting the toolkit."""
        try:
            self.data.cpk_to_mc_overrides(reload=True)
            self.data.custom_palettes(reload=True)
        except Exception:
            pass
        self.coordinator._tile_provider = None
        if self.coordinator._seam_checker is not None:
            self.coordinator._seam_checker.invalidate()
        self.coordinator.inspector.clear("Tileset overrides reloaded. Click a map cell again.")
        mixed = self.coordinator.views["android_mobile_ts"]
        mixed._and_tiles = None
        mixed._pending_render = bool(mixed.selected_key())
        # invalidate the reverse-lookup cache so the new routing is seen
        if hasattr(self.data, "_cpk_to_mc_inv_cache"):
            self.data._cpk_to_mc_inv_cache = None
        # drop this tab's rendered-tileset caches
        self._and_tiles = None
        self._mob_tiles = None
        self._mob_resolvers = {}
        # re-render the current selection
        try:
            self._on_select()
        except Exception:
            self.refresh_list()

    def selected_key(self):
        selected = self.listbox.curselection()
        if not selected or selected[0] >= len(self._visible_indices):
            return self._selection_key
        index = self._visible_indices[selected[0]]
        return self._records[index].key

    def refresh_list(self):
        previous = self.selected_key()
        catalogue = self.coordinator.catalogue
        self._records = catalogue.mobile if self.mode == "mobile" else catalogue.android
        self._selection_key = previous if any(r.key == previous for r in self._records) else None
        self._mob_maps = [(r.slot, f"mpk{r.pack}.dat", r.offset, r.parsed)
                          for r in catalogue.mobile]
        self._and_maps = [(r.map_id, r.parsed) for r in catalogue.android]
        self._last_rendered_key = None
        self._filter_list(previous)
        self._ov_available = []
        self._current_parsed = None
        self.viewer.show(None)
        self.warn.configure(text=f"{len(self._records)} maps; choose a map to display." if not previous
                            else "Sources refreshed.")
        if previous in catalogue.records:
            self.select_key(previous, render=self.coordinator.active_view() is self)

    def _filter_list(self, preferred=None):
        key = preferred if preferred is not None else self.selected_key()
        query = self._search_var.get().casefold().split()
        self.listbox.delete(0, "end")
        self._visible_indices = []
        for index, record in enumerate(self._records):
            text = record.label
            if all(term in (text + " " + record.key).casefold() for term in query):
                self._visible_indices.append(index)
                self.listbox.insert("end", text)
                if record.key == key:
                    self.listbox.selection_set(len(self._visible_indices) - 1)

    def select_key(self, key, render=False):
        index = next((i for i, r in enumerate(self._records) if r.key == key), None)
        if index is None:
            return False
        if index not in self._visible_indices:
            self._search_var.set("")
        row = self._visible_indices.index(index)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(row)
        self.listbox.see(row)
        self._selection_key = key
        self._pending_render = key != self._last_rendered_key
        if render and self._pending_render:
            self._on_select(notify=False)
        return True

    def _on_select(self, _ev=None, notify=True):
        key = self.selected_key()
        if key is None:
            return
        if _ev is not None and key == self._last_rendered_key:
            return
        self._selection_key = key
        record = self.coordinator.catalogue.records[key]
        count = 2 if self.mode == "mobile" else len(record.parsed["layers"])
        self._set_layer_count(count)
        same = key == self._last_rendered_key
        x, y = self.viewer.canvas.xview()[0], self.viewer.canvas.yview()[0]
        if not same:
            self.viewer.show(None)
        self._gap_groups = []
        if self._render_context.get("map_key") != key:
            self._render_context = {}
        self._render_selected()
        if self.mode == "android_mobile_ts":
            from .gap_review import review_map, summary
            self._gap_groups = review_map(self._render_context, self.coordinator.mobile_tile_provider(),
                                          self.data.obb_files or {})
            self._gap_status.configure(text=summary(self._gap_groups))
            self._draw_cell_marker()
        self._last_rendered_key = key
        self._pending_render = False
        self.update_idletasks()
        self.viewer.canvas.xview_moveto(x if same else 0)
        self.viewer.canvas.yview_moveto(y if same else 0)
        if notify:
            self.coordinator.map_selected(self)

    def _set_layer_count(self, count):
        while len(self._layer_visible) < count:
            index = len(self._layer_visible)
            variable = tk.BooleanVar(value=True)
            self._layer_visible.append(variable)
            self._layer_buttons.append(ttk.Checkbutton(
                self._layer_controls, text=f"Layer {index}", variable=variable, command=self._on_layer_toggle))
        for index, button in enumerate(self._layer_buttons):
            if index < count:
                button.pack(side="left", padx=4)
            else:
                button.pack_forget()

    def ensure_rendered(self):
        if self._pending_render:
            self._on_select(notify=False)

    def _show_chunk_hex(self):
        """Show a hex dump of the currently selected Android map chunk,
        with annotations marking the header / tile data / event regions."""
        if (self.src.get() not in ("android", "android_mobile_ts")
                or not self._current_parsed
                or "_raw_chunk" not in self._current_parsed):
            messagebox.showinfo("Chunk hex",
                                "Select an Android map first.")
            return

        parsed = self._current_parsed
        raw = parsed["_raw_chunk"]
        w = parsed["w"]; h = parsed["h"]; n = w * h
        import struct as st
        end_field = st.unpack(">I", raw[:4])[0]
        n_layers = parsed["n_layers"]
        if n_layers == 2 and end_field >= n*4 + 12:
            tile_start = end_field - n*4
        else:
            tile_start = end_field - n*2

        win = tk.Toplevel(self)
        mpkh_lbl = parsed.get("_mpkh", "?")
        pack_lbl = parsed.get("_pack", "?")
        win.title(f"Chunk hex: mpkh{mpkh_lbl}/p{pack_lbl}/map{self._current_map_id}  "
                  f"({len(raw)} bytes)")
        win.geometry("980x680")

        info = ttk.Label(win,
            text=(f"Chunk size: {len(raw)} bytes  ·  "
                  f"end_field (BE u32 @ +0): {end_field}  ·  "
                  f"map dims: {w}×{h} = {n} cells  ·  "
                  f"layers: {n_layers}  ·  "
                  f"tile_start: {tile_start}  ·  "
                  f"event region: {end_field}..{len(raw)} "
                  f"({max(0, len(raw)-end_field)} bytes)"),
            justify="left", font=("TkDefaultFont", 9, "bold"))
        info.pack(fill="x", padx=8, pady=(8, 4))

        # Color regions: header=cyan, tiles=yellow, events=pink
        txt = ScrolledText(win, wrap="none", font=("Courier", 9))
        txt.pack(fill="both", expand=True, padx=8, pady=4)
        txt.tag_configure("header", background="#cef")
        txt.tag_configure("tiles", background="#ffe")
        txt.tag_configure("events", background="#fcc")
        txt.tag_configure("special", background="#f80", foreground="white")

        # Build hex dump
        lines = []
        for off in range(0, len(raw), 16):
            row_b = raw[off:off+16]
            hex_s = " ".join(f"{b:02x}" for b in row_b)
            asc_s = "".join(chr(b) if 32 <= b < 127 else "." for b in row_b)
            lines.append((off, f"+{off:6d}: {hex_s:<48}  {asc_s}\n"))

        for off, line in lines:
            line_start = txt.index("end-1c")
            txt.insert("end", line)
            line_end = txt.index("end-1c")
            # Tag region
            if off < tile_start:
                txt.tag_add("header", line_start, line_end)
            elif off < end_field:
                txt.tag_add("tiles", line_start, line_end)
            else:
                txt.tag_add("events", line_start, line_end)

        # Legend
        legend = ttk.Frame(win); legend.pack(fill="x", padx=8, pady=4)
        ttk.Label(legend, text="Legend:",
                  font=("TkDefaultFont", 9, "bold")).pack(side="left")
        for txt_, bg in [("Header", "#cef"),
                          ("Tile data", "#ffe"),
                          ("Events / post-data", "#fcc")]:
            lbl = tk.Label(legend, text=f" {txt_} ", bg=bg, width=18)
            lbl.pack(side="left", padx=4)

        ttk.Button(win, text="Close",
                   command=win.destroy).pack(pady=4)

    def _show_obb_inventory(self):
        """Pop up a window listing all mc*.png files found in the obb,
        so the user can see which tileset entry_ids are available and
        which are absent (explaining why some maps render wrong)."""
        obb = self.data.obb_files
        if not obb:
            messagebox.showinfo("Obb inventory", "No .obb loaded.")
            return

        # Collect mc*.png entries
        mc_entries = {}   # eid -> list of variant indices
        other_files = []
        for k in sorted(obb):
            name = Path(k).name
            if name.startswith("mc") and name.endswith(".png"):
                try:
                    stem = name[2:-4]
                    parts = stem.split("_")
                    eid  = int(parts[0])
                    var  = int(parts[1]) if len(parts) > 1 else 0
                    mc_entries.setdefault(eid, []).append(var)
                except Exception:
                    other_files.append(k)
            elif not name.endswith(".png"):
                other_files.append(k)

        win = tk.Toplevel(self)
        win.title("Obb file inventory")
        win.geometry("700x500")
        ttk.Label(win,
                  text=f"mc*.png tilesets: {len(mc_entries)} unique entry_ids   "
                       f"Other files: {len(other_files)}",
                  anchor="w").pack(fill="x", padx=8, pady=4)

        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=4)

        # Tab 1: mc*.png entry_ids
        mc_frame = ttk.Frame(nb); nb.add(mc_frame, text="mc*.png tilesets")
        mc_txt = ScrolledText(mc_frame, wrap="none", font=("Courier", 10))
        mc_txt.pack(fill="both", expand=True)
        if mc_entries:
            lines = ["entry_id  variants"]
            lines.append("--------  --------")
            for eid in sorted(mc_entries):
                vars_str = ", ".join(str(v) for v in sorted(mc_entries[eid]))
                lines.append(f"{eid:8d}  [{vars_str}]")
            mc_txt.insert("1.0", "\n".join(lines))
        else:
            mc_txt.insert("1.0", "(no mc*.png files found in obb)")

        # Tab 2: other files
        other_frame = ttk.Frame(nb); nb.add(other_frame, text="Other files")
        other_txt = ScrolledText(other_frame, wrap="none", font=("Courier", 10))
        other_txt.pack(fill="both", expand=True)
        other_txt.insert("1.0", "\n".join(sorted(other_files))
                         if other_files else "(none)")

        ttk.Button(win, text="Close", command=win.destroy).pack(pady=6)

    def _render_selected(self, _ev=None):
        sel = self.listbox.curselection()
        if not sel: return
        idx = self._visible_indices[sel[0]]
        if self.src.get() == "mobile":
            if idx >= len(self._mob_maps): return
            slot, mpk_name, off, parsed = self._mob_maps[idx]
            if self._mob_tiles is None:
                self.warn.configure(text="Loading mobile tilesets…")
                self.update_idletasks()
                self._mob_resolvers = {s: MobileTilesetResolver(files)
                                       for s, files in self.data.sp_slots.items() if files}
                self._mob_tiles = {}  # native sheets are rendered on demand
            img = self._render_mobile(parsed, slot)
            if img is not None:
                self.viewer.show(
                    img,
                    f"{slot} · {mpk_name} · @0x{off:x} · {parsed['name']}")
                self.warn.configure(text=f"{parsed['w']}×{parsed['h']} · "
                    f"cpk{parsed['ts0_id']} palette {parsed['pal0']} / "
                    f"cpk{parsed['ts1_id']} palette {parsed['pal1']}")
        else:
            if idx >= len(self._and_maps): return
            mid, parsed = self._and_maps[idx]
            # Set the active map id BEFORE rendering — _render_android()
            # reads self._current_map_id when looking up overrides / running
            # the engine parser. If we set it after the render call, slot 0/1
            # would be resolved against the *previous* map's id.
            self._current_map_id = mid
            mode = self.src.get()
            if self._and_tiles is None:
                self.warn.configure(text="Loading Android tilesets…")
                self.update_idletasks()
                if mode == "android_mobile_ts":
                    base_cb = self._collect_android_with_mobile_tilesets()
                    # Wrap so missing tilesets render as MAGENTA — a strong
                    # visual cue that this mc_id has no mobile cpk equivalent
                    # (i.e. content the mobile version is missing). Without
                    # this, missing tiles silently fell through to transparent
                    # and made the whole map look empty.
                    self._and_tiles = self._wrap_with_magenta_fallback(base_cb)
                else:
                    self._and_tiles = self._collect_android_tilesets()

            # --- build available mc*.png inventory from obb ---
            obb = self.data.obb_files or {}
            avail_eids = set()
            for k in obb:
                name = Path(k).name
                if name.startswith("mc") and name.endswith(".png"):
                    try:
                        stem = name[2:-4]           # strip "mc" and ".png"
                        eid  = int(stem.split("_")[0])
                        avail_eids.add(eid)
                    except Exception:
                        pass

            img = self._render_android(parsed)
            if img is not None:
                # Report the ACTUAL slot tilesets the engine will use, not
                # the raw (mc_type=0, high_byte) pairs from the parser. The
                # cell high_byte is a slot selector (0 = slot 0, 1 = slot 1),
                # NOT a variant of the same mc_id.
                ts = self._and_tiles
                slots = []
                missing = set()
                raw_chunk = parsed.get("_raw_chunk")
                engine_info = parse_android_map_engine(raw_chunk) if raw_chunk else None
                # Figure out which high_bytes actually appear in cells.
                hbs_in_use = set()
                for layer in parsed["layers"]:
                    for (mc_type, hb, _) in layer:
                        hbs_in_use.add(hb)
                # For the magenta-fallback wrapper used in android_mobile_ts
                # mode, the wrapper exposes `.missing` directly — we have to
                # ask it explicitly because the call NEVER returns None
                # there (a magenta placeholder is always returned).
                fallback_missing = getattr(ts, "missing", None)
                if engine_info is not None:
                    for slot_idx, hb in ((0, 0), (1, 1)):
                        mc = engine_info[f"mc_id_slot{slot_idx}"]
                        v  = engine_info[f"variant_slot{slot_idx}"]
                        if mc < 0:
                            continue
                        if hb not in hbs_in_use:
                            continue  # slot configured but no cells use it
                        slots.append((mc, v))
                        if callable(ts):
                            # First, sanity-call the cache so the wrapper's
                            # `.missing` set is populated for this slot.
                            ts(mc, v)
                            if fallback_missing is not None:
                                if (mc, v) in fallback_missing:
                                    missing.add((mc, v))
                            elif ts(mc, v) is None:
                                missing.add((mc, v))
                else:
                    # Engine parse failed — fall back to legacy display
                    for layer in parsed["layers"]:
                        for (mc_type, variant, _) in layer:
                            key = (mc_type, variant)
                            if key not in slots:
                                slots.append(key)
                                if callable(ts):
                                    ts(mc_type, variant)
                                    if fallback_missing is not None:
                                        if key in fallback_missing:
                                            missing.add(key)
                                    elif ts(mc_type, variant) is None:
                                        missing.add(key)
                used_str = " ".join(f"mc{t}_{v}" for t, v in slots)
                if mode == "android_mobile_ts":
                    miss_str = (
                        f" | NO MOBILE CPK FOR: "
                        + " ".join(f"mc{t}_{v}" for t, v in sorted(missing))
                        if missing else "")
                    provider = self._collect_android_with_mobile_tilesets()
                    held = set(slots) & getattr(provider, "pending_review", set())
                    unavailable = set(slots) & getattr(provider, "approved_unavailable", {}).keys()
                    if held:
                        miss_str += " | Android pending review: " + " ".join("mc%d_%d" % key for key in sorted(held))
                    if unavailable:
                        miss_str += " | Approved sources unavailable: " + " ".join("mc%d_%d" % key for key in sorted(unavailable))
                else:
                    miss_str = (
                        " | MISSING: "
                        + " ".join(f"mc{t}_{v}" for t, v in sorted(missing))
                        if missing else "")
                self.warn.configure(
                    text=f"map{mid} {parsed['w']}×{parsed['h']}  "
                         f"tilesets: {used_str}{miss_str}")
                self.viewer.show(img, f"map{mid}")
                self._current_parsed = parsed
                self._current_map_id = mid
                # Detect rendered tile size by sampling first non-None ts
                ts = self._and_tiles
                self._current_render_tile_size = 32
                if callable(ts):
                    for layer in parsed["layers"]:
                        for (mc_type, variant, _) in layer:
                            tsi = ts(mc_type, variant)
                            if tsi is not None:
                                self._current_render_tile_size = (
                                    32 if tsi.width >= 512 else 16)
                                break
                        if self._current_render_tile_size != 32:
                            break
                self._rebuild_tileset_picker(parsed)

    def _collect_mobile_tilesets(self):
        """Build per-chapter MobileTilesetResolvers; return flat by_global dict."""
        self._mob_resolvers = {}
        out = {}
        for slot, files in self.data.sp_slots.items():
            if not files:
                continue
            res = MobileTilesetResolver(files)
            self._mob_resolvers[slot] = res
            for eid, img in res.get_all_tilesets().items():
                if eid not in out:
                    out[eid] = img
        return out

    def _collect_android_tilesets(self):
        """Return a callable (mc_type, variant) -> PIL Image, lazy-loaded from obb."""
        png_cache = {}   # (mc_type, variant) -> Image or None
        obb = self.data.obb_files or {}

        def get(mc_type, variant=0):
            key = (mc_type, variant)
            if key in png_cache:
                return png_cache[key]
            # Try mc{type}_{variant}.png, fall back to mc{type}_0.png
            for try_var in (variant, 0):
                target = f"mc{mc_type}_{try_var}.png"
                for k in obb:
                    if Path(k).name == target:
                        try:
                            img = Image.open(io.BytesIO(obb[k])).convert("RGBA")
                            png_cache[key] = img
                            return img
                        except Exception:
                            break
            png_cache[key] = None
            return None

        return get

    def _wrap_with_magenta_fallback(self, base_cb):
        """
        Wrap a (mc_id, variant) -> Image|None callable so that None becomes a
        512×512 magenta image. Used for the 'Android, mobile tilesets' mode:
        when a requested mc_id has no mobile cpk equivalent in any loaded
        .sp slot, the resulting magenta tiles immediately show the user
        which parts of the map have no mobile counterpart — exactly the
        kind of 'what's missing from the mobile version?' information that
        powers the reverse-engineering workflow.

        The returned callable also has two attributes the caller can inspect
        to render a coverage report:
            `.matched` — set of (mc_id, variant) tuples that resolved to a
                         real mobile tileset
            `.missing` — set of (mc_id, variant) tuples that fell back to
                         magenta because no mobile cpk matches
        """
        magenta = Image.new("RGBA", (512, 512), (255, 0, 255, 255))
        matched = set()
        missing = set()

        def get(mc_id, variant=0):
            img = base_cb(mc_id, variant)
            key = (mc_id, variant)
            if img is None:
                missing.add(key)
                return magenta
            matched.add(key)
            return img

        get.matched = matched
        get.missing = missing
        return get

    def _collect_android_with_mobile_tilesets(self):
        """Shared palette-aware Mobile substitution used by previews and exports."""
        if hasattr(self, "coordinator"):
            return self.coordinator.mobile_tile_provider()
        from ..tilesets.substitution import mobile_tileset_provider
        return mobile_tileset_provider(self.data, with_provenance=True, use_bundled=False, use_approved=True)

    def _render_mobile(self, parsed, slot_label=None):
        # delegate to ExtractTab.render with our cached tilesets
        helper = self._extract_helper
        if helper is None:
            helper = self._extract_helper = ExtractTab(self, self.data)
            helper.pack_forget()  # invisible — we just borrow its methods
        helper._mob_resolvers = getattr(self, "_mob_resolvers", {}) or {}
        return helper._render_mobile_map(parsed, slot_label=slot_label,
                                         visible_layers=[v.get() for v in self._layer_visible])

    def _rebuild_tileset_picker(self, parsed):
        """Repopulate the tileset picker table for the currently selected Android map."""
        # Destroy old rows
        for child in self._ov_inner.winfo_children():
            child.destroy()
        self._ov_row_vars.clear()

        if self.src.get() not in ("android", "android_mobile_ts") or not parsed:
            return

        # Build sorted list of available mc files from obb (once per session)
        if not self._ov_available:
            obb = self.data.obb_files or {}
            mc_files = set()
            for k in obb:
                nm = Path(k).name
                if nm.startswith("mc") and nm.endswith(".png"):
                    mc_files.add(nm[:-4])   # "mc3_1" etc.
            self._ov_available = sorted(mc_files,
                key=lambda s: (int(s.split("_")[0][2:]),
                               int(s.split("_")[1]) if "_" in s else 0))
            # Populate secondary tileset dropdown too
            if hasattr(self, "_secondary_combo"):
                self._secondary_combo.configure(values=self._ov_available)

        # The per-cell `variant` slot in the parser tuple is the cell's
        # high_byte (0 = slot 0, 1 = slot 1). For each high_byte actually
        # USED by the map, show one row mapping to that slot's tileset
        # (mc_id + variant) as resolved by the engine parser.
        ts = self._and_tiles
        hbs_in_use = set()
        for layer in parsed["layers"]:
            for (_mc, hb, _) in layer:
                hbs_in_use.add(hb)

        # Resolve slot 0 and slot 1 from the engine. User-confirmed overrides
        # take precedence for slot 0.
        raw_chunk = parsed.get("_raw_chunk", b"")
        try:
            group = int(str(parsed.get("_mpkh", "")).strip() or -1)
        except Exception:
            group = -1
        pack = parsed.get("_pack", -1)
        map_id = getattr(self, "_current_map_id", None)
        slot0_mc = slot0_v = slot1_mc = slot1_v = None
        engine_info = parse_android_map_engine(raw_chunk) if raw_chunk else None
        if engine_info is not None:
            slot0_mc = engine_info["mc_id_slot0"]
            slot0_v  = engine_info["variant_slot0"]
            slot1_mc = engine_info["mc_id_slot1"]
            slot1_v  = engine_info["variant_slot1"]
        ov_entry = (self.data.mc_overrides().get("by_map", {}).get(
                    map_key(group, pack, map_id))
                    if (map_id is not None and group >= 0 and pack != -1)
                    else None)
        if ov_entry and ov_entry.get("user_confirmed"):
            slot0_mc = ov_entry.get("mc_id", slot0_mc)
            slot0_v  = ov_entry.get("variant", slot0_v)

        # Build the row list: one per high_byte actually used
        rows = []
        for hb in sorted(hbs_in_use):
            if hb == 0 and slot0_mc is not None and slot0_mc >= 0:
                rows.append((hb, slot0_mc, slot0_v))
            elif hb == 1 and slot1_mc is not None and slot1_mc >= 0:
                rows.append((hb, slot1_mc, slot1_v))
            else:
                # Fallback: no engine info; show placeholder
                rows.append((hb, 0, hb))

        for high_byte, mc_type, orig_var in rows:
            row = ttk.Frame(self._ov_inner)
            row.pack(fill="x", pady=1)

            cur_file  = f"mc{mc_type}_{orig_var}"
            present   = ts is not None and callable(ts) and ts(mc_type, orig_var) is not None
            status    = "✓ OK" if present else "✗ missing"
            status_fg = "#080" if present else "#a00"

            ttk.Label(row, text=f"high_byte {high_byte} (slot {high_byte})",
                      width=20, anchor="w").pack(side="left")
            ttk.Label(row, text=cur_file, width=16, anchor="w").pack(side="left")

            # Combo: default to current (or override target if set)
            key = (mc_type, orig_var)
            if key in self._ts_override:
                new_mc, new_var = self._ts_override[key]
                default_choice = f"mc{new_mc}_{new_var}"
            else:
                default_choice = cur_file
            combo_var = tk.StringVar(value=default_choice)
            combo = ttk.Combobox(row, textvariable=combo_var,
                                 values=self._ov_available,
                                 state="readonly", width=20)
            combo.pack(side="left", padx=4)

            status_lbl = ttk.Label(row, text=status, width=8,
                                   foreground=status_fg, anchor="w")
            status_lbl.pack(side="left")

            self._ov_row_vars[key] = (combo_var, orig_var)

        # Scroll to top
        self._ov_canvas.yview_moveto(0)

    def _on_layer_toggle(self):
        """Re-render current map with new layer settings."""
        self._and_tiles = None
        self._on_select()

    def _on_tile_click(self, event):
        """Handler for clicks on the rendered map; shows tile inspector."""
        key = self.selected_key()
        record = self.coordinator.catalogue.records.get(key)
        if record is None or self.viewer._img is None:
            return
        # Translate canvas click → image coords (account for scroll + zoom)
        canvas = self.viewer.canvas
        cx = canvas.canvasx(event.x)
        cy = canvas.canvasy(event.y)
        zoom = max(1, int(getattr(self.viewer, "_zoom", 1)))
        ix = int(cx) // zoom
        iy = int(cy) // zoom

        TS = self.viewer._img.width // record.parsed["w"]
        col = ix // TS
        row = iy // TS

        parsed = record.parsed
        if not (0 <= col < parsed["w"] and 0 <= row < parsed["h"]):
            return

        self.coordinator.inspector.inspect(self, col, row)

    def _draw_cell_marker(self):
        canvas = self.viewer.canvas
        canvas.delete("seam-review-edge")
        if self._seam_marker and self.viewer._img is not None:
            key, col, row, direction = self._seam_marker
            if key == self.selected_key():
                side = self._render_context.get("tile_size",32) * max(1,int(self.viewer._zoom))
                x, y = col*side, row*side
                points = (x+side,y,x+side,y+side) if direction == "right" else (x,y+side,x+side,y+side)
                canvas.create_line(*points, fill="#ff38df", width=5, tags="seam-review-edge")
        canvas.delete("coverage-review")
        if self.mode == "android_mobile_ts" and self.viewer._img is not None:
            from .gap_review import COLORS
            size = self._render_context.get("tile_size", 32) * max(1, int(self.viewer._zoom))
            for group in self._gap_groups:
                if group["map_key"] != self.selected_key():
                    continue
                category = group["category"]
                show = self._gap_android.get() if category == "android" else self._gap_highlight.get()
                if show and category in COLORS:
                    for col, row in group["positions"]:
                        x, y = col * size, row * size
                        canvas.create_rectangle(x+1, y+1, x+size-1, y+size-1,
                            outline=COLORS[category], width=2, tags="coverage-review")
        canvas.delete("linked-inspection-cell")
        if not self._inspection_marker or self.viewer._img is None:
            return
        key, col, row, _layer = self._inspection_marker
        record = self.coordinator.catalogue.records.get(key)
        if key != self.selected_key() or record is None:
            return
        size = self.viewer._img.width // record.parsed["w"]
        zoom = max(1, int(self.viewer._zoom))
        x, y, side = col * size * zoom, row * size * zoom, size * zoom
        canvas.create_rectangle(x, y, x+side, y+side, outline="#111111", width=4, tags="linked-inspection-cell")
        canvas.create_rectangle(x, y, x+side, y+side, outline="#ffe14a", width=2, tags="linked-inspection-cell")

    def _show_tile_inspector(self, col, row, cell_idx, layer_data):
        """Pop a window showing the clicked tile's raw data + tileset preview."""
        parsed = self._current_parsed
        mpkh_lbl = parsed.get("_mpkh", "?")
        pack_lbl = parsed.get("_pack", "?")
        win = tk.Toplevel(self)
        win.title(f"Tile inspector: cell ({col}, {row})  "
                  f"[mpkh{mpkh_lbl}/p{pack_lbl}/map{self._current_map_id}]")
        win.geometry("860x720")

        info = ttk.Frame(win); info.pack(fill="x", padx=8, pady=6)
        ttk.Label(info,
                  text=f"Cell position: ({col}, {row})    "
                       f"linear index: {cell_idx}    "
                       f"map: {self._current_map_id} "
                       f"({self._current_parsed['w']}×{self._current_parsed['h']})    "
                       f"layers: {self._current_parsed['n_layers']}",
                  font=("TkDefaultFont", 10, "bold")).pack(anchor="w")

        # Resolve slot tilesets from the engine parser (slot 0 / slot 1).
        # The cell high_byte selects which slot's tileset to load.
        raw_chunk = parsed.get("_raw_chunk", b"")
        engine_info = parse_android_map_engine(raw_chunk) if raw_chunk else None
        if engine_info is not None:
            slot_mc = (engine_info["mc_id_slot0"], engine_info["mc_id_slot1"])
            slot_v  = (engine_info["variant_slot0"], engine_info["variant_slot1"])
        else:
            slot_mc = (0, 0); slot_v = (0, 0)

        # Per-layer breakdown
        for (L, mc_type, variant, tile_num, hb) in layer_data:
            frm = ttk.LabelFrame(win, text=f"Layer {L}")
            frm.pack(fill="x", expand=False, padx=8, pady=4)

            # high_byte is the slot selector (0 or 1). The actual mc_id +
            # variant come from the engine-parsed slot table in the map header.
            slot_idx = hb if hb in (0, 1) else 0
            sm = slot_mc[slot_idx]
            sv = slot_v[slot_idx]
            if sm < 0:
                ts_label = f"(slot {slot_idx} unconfigured — mc_id = -1)"
                file_label = "(no tileset)"
            else:
                ts_label = f"slot {slot_idx} → mc{sm}_{sv}"
                file_label = f"mc{sm}_{sv}.png"
            txt = (
                f"Raw tile word:  high_byte=0x{hb:02x} ({hb})    "
                f"low_byte=0x{tile_num:02x} ({tile_num})\n"
                f"High byte:      slot selector → {ts_label}\n"
                f"Loads file:     {file_label}\n"
                f"Tile in sheet:  column={tile_num % 16}, row={tile_num // 16}"
            )
            ttk.Label(frm, text=txt, justify="left",
                      font=("Courier", 9)).pack(anchor="w", padx=6, pady=4)

            # Show the actual tile image at 4× scale (use slot tileset, not raw cell)
            ts_callable = self._and_tiles
            preview_mc, preview_var = (sm, sv) if sm >= 0 else (mc_type, variant)
            ts_img = (ts_callable(preview_mc, preview_var)
                      if callable(ts_callable) else None)
            if ts_img is not None:
                TS_src = 32 if ts_img.width >= 512 else 16
                tcols = max(1, ts_img.width // TS_src)
                tx = (tile_num % tcols) * TS_src
                ty = (tile_num // tcols) * TS_src
                if (tx + TS_src <= ts_img.width and
                        ty + TS_src <= ts_img.height):
                    crop = ts_img.crop((tx, ty, tx+TS_src, ty+TS_src))
                    crop = crop.resize((TS_src*4, TS_src*4), Image.NEAREST)
                    photo = ImageTk.PhotoImage(crop)
                    img_lbl = ttk.Label(frm, image=photo)
                    img_lbl.image = photo
                    img_lbl.pack(anchor="w", padx=6, pady=4)

            # Per-layer override — key on the SLOT tileset (sm, sv), not on
            # the cell's raw (mc_type=0, hb) pair, since that's what the
            # renderer queries the tileset cache with.
            ov_row = ttk.Frame(frm); ov_row.pack(fill="x", padx=6, pady=4)
            if sm >= 0:
                ov_orig_mc, ov_orig_var = sm, sv
            else:
                ov_orig_mc, ov_orig_var = mc_type, variant
            ttk.Label(ov_row,
                      text=f"Replace mc{ov_orig_mc}_{ov_orig_var} with:"
                      ).pack(side="left")
            key = (ov_orig_mc, ov_orig_var)
            if key in self._ts_override:
                nm, nv = self._ts_override[key]
                cur_choice = f"mc{nm}_{nv}"
            else:
                cur_choice = f"mc{ov_orig_mc}_{ov_orig_var}"
            cv = tk.StringVar(value=cur_choice)
            cb = ttk.Combobox(ov_row, textvariable=cv,
                              values=self._ov_available,
                              state="readonly", width=18)
            cb.pack(side="left", padx=4)

            def apply_local(orig_mc=ov_orig_mc, orig_var=ov_orig_var, var=cv):
                val = var.get()
                try:
                    stem = val[2:]  # strip "mc"
                    parts = stem.split("_")
                    new_mc = int(parts[0])
                    new_var = int(parts[1]) if len(parts) > 1 else 0
                    if (new_mc, new_var) != (orig_mc, orig_var):
                        self._ts_override[(orig_mc, orig_var)] = (new_mc, new_var)
                    else:
                        self._ts_override.pop((orig_mc, orig_var), None)
                    self._and_tiles = None
                    self._on_select()
                except Exception:
                    pass
            ttk.Button(ov_row, text="Apply & re-render",
                       command=apply_local).pack(side="left", padx=4)

        # ── Neighbor bytes table ────────────────────────────────────────────
        nbr_frm = ttk.LabelFrame(win, text="Neighboring cells (raw tile words)")
        nbr_frm.pack(fill="both", expand=True, padx=8, pady=4)
        nbr_txt = ScrolledText(nbr_frm, wrap="none", font=("Courier", 8),
                               height=10)
        nbr_txt.pack(fill="both", expand=True)

        parsed = self._current_parsed
        w_map = parsed["w"]; h_map = parsed["h"]
        out_lines = []
        for L, layer in enumerate(parsed["layers"]):
            out_lines.append(f"--- Layer {L} ---  "
                             f"(showing 9×9 around cell ({col},{row})):")
            header = "        " + "".join(f" col{c:3d}" for c in
                                          range(max(0, col-4),
                                                min(w_map, col+5)))
            out_lines.append(header)
            for r in range(max(0, row-4), min(h_map, row+5)):
                cells_str = []
                for c in range(max(0, col-4), min(w_map, col+5)):
                    ci = r * w_map + c
                    if ci < len(layer):
                        mt, vr, tn = layer[ci]
                        hb_ = (mt << 1) | vr
                        marker = "*" if (c == col and r == row) else " "
                        cells_str.append(f"{marker}{hb_:02x}{tn:02x} ")
                    else:
                        cells_str.append("       ")
                out_lines.append(f"row{r:3d}: " + "".join(cells_str))
            out_lines.append("")
        out_lines.append("(* = clicked cell. Format: high_byte+low_byte hex)")
        nbr_txt.insert("1.0", "\n".join(out_lines))
        nbr_txt.configure(state="disabled")

        # ── Chunk header dump ───────────────────────────────────────────────
        hdr_frm = ttk.LabelFrame(win, text="Chunk header (first 80 bytes)")
        hdr_frm.pack(fill="x", padx=8, pady=4)
        hdr_txt = ScrolledText(hdr_frm, wrap="none", font=("Courier", 9),
                               height=6)
        hdr_txt.pack(fill="x")
        raw_chunk = parsed.get("_raw_chunk", b"")
        if raw_chunk:
            lines = []
            for o in range(0, min(80, len(raw_chunk)), 16):
                row_b = raw_chunk[o:o+16]
                hex_s = " ".join(f"{b:02x}" for b in row_b)
                asc_s = "".join(chr(b) if 32 <= b < 127 else "."
                                for b in row_b)
                lines.append(f"+{o:3d}: {hex_s:<48}  {asc_s}")
            hdr_txt.insert("1.0", "\n".join(lines))
        hdr_txt.configure(state="disabled")

        ttk.Button(win, text="Close",
                   command=win.destroy).pack(pady=8)

    def _apply_override(self):
        """Read all combo selections and re-render.
        _ts_override maps (orig_mc_type, orig_variant) -> (new_mc_type, new_variant)
        so the user can route a tile to a totally different mc file."""
        new_ov = {}
        for (orig_mc, orig_var), (combo_var, _) in self._ov_row_vars.items():
            val = combo_var.get()   # "mc{N}_{V}"
            try:
                # Parse mc_type AND variant from the selection
                stem = val[2:]  # strip "mc"
                parts = stem.split("_")
                new_mc = int(parts[0])
                new_var = int(parts[1]) if len(parts) > 1 else 0
                if (new_mc, new_var) != (orig_mc, orig_var):
                    new_ov[(orig_mc, orig_var)] = (new_mc, new_var)
            except Exception:
                pass
        self._ts_override = new_ov
        self._and_tiles = None
        self._on_select()

    def _clear_override(self):
        self._ts_override = {}
        self._and_tiles = None
        # Reset all combo vars to their original values
        for (orig_mc, orig_var), (combo_var, _) in self._ov_row_vars.items():
            combo_var.set(f"mc{orig_mc}_{orig_var}")
        self._on_select()

    def _render_android(self, parsed):
        helper = self._extract_helper
        if helper is None:
            helper = self._extract_helper = ExtractTab(self, self.data)
            helper.pack_forget()

        # If user has forced a specific layer count, re-parse the raw chunk
        forced = getattr(self, "_force_layers", None)
        forced_n = forced.get() if forced is not None else "auto"
        raw_chunk = parsed.get("_raw_chunk")
        if forced_n in ("1", "2") and raw_chunk:
            re_parsed = parse_android_map_chunk(raw_chunk,
                                                force_layers=int(forced_n))
            if re_parsed:
                # Preserve ALL bookkeeping metadata that _collect_android_maps
                # attached to the original parsed dict — otherwise lookups
                # like mc_overrides resolution silently fail because _mpkh /
                # _pack go missing in the re-parse path.
                for k in ("_hdr", "_raw_chunk", "_mpkh", "_pack", "_key"):
                    if k in parsed:
                        re_parsed[k] = parsed[k]
                re_parsed["_raw_chunk"] = raw_chunk  # ensure even if absent
                parsed = re_parsed
                # Update the cached map list entry too
                for i, (mid, p) in enumerate(self._and_maps):
                    if p is self._current_parsed:
                        self._and_maps[i] = (mid, parsed)
                        self._current_parsed = parsed
                        break

        # Apply layer visibility toggles
        visible = getattr(self, "_layer_visible", None)
        layers = list(parsed["layers"])
        if visible is not None:
            layers = [layer if i >= len(visible) or visible[i].get() else []
                      for i, layer in enumerate(layers)]

        # Apply routing rule (experimental): possibly remap (mc_type, variant)
        # based on the low byte (tile number).
        routing = getattr(self, "_routing_mode", None)
        routing_mode = routing.get() if routing is not None else "direct"
        threshold = None
        if routing_mode == "high_half":
            threshold = 192
        elif routing_mode == "high_half_128":
            threshold = 128
        elif routing_mode == "high_half_64":
            threshold = 64

        if threshold is not None:
            # Parse secondary tileset selection
            sec_str = getattr(self, "_secondary_var", None)
            sec_str = sec_str.get() if sec_str is not None else "mc1_0"
            try:
                sec_type = int(sec_str.split("_")[0][2:])
                sec_var = int(sec_str.split("_")[1])
            except Exception:
                sec_type, sec_var = 1, 0
            # Remap any cell with low_byte >= threshold to secondary tileset
            new_layers = []
            for layer in layers:
                new_layer = []
                for (mc_type, variant, tile_num) in layer:
                    if tile_num >= threshold:
                        new_layer.append((sec_type, sec_var, tile_num))
                    else:
                        new_layer.append((mc_type, variant, tile_num))
                new_layers.append(new_layer)
            layers = new_layers

        rendered_parsed = dict(parsed)
        rendered_parsed["layers"] = layers
        rendered_parsed["n_layers"] = len(layers)

        # Build a ts_cache that respects (mc_type, variant) overrides
        base_ts = self._and_tiles if self._and_tiles is not None else (lambda a,b: None)
        override = dict(getattr(self, "_ts_override", {}))
        if override and callable(base_ts):
            def ts_with_override(mc_type, variant=0):
                key = (mc_type, variant)
                if key in override:
                    new_mc, new_var = override[key]
                    return base_ts(new_mc, new_var)
                return base_ts(mc_type, variant)
            ts_cache = ts_with_override
        else:
            ts_cache = base_ts
        helper._map_ts_override = {}

        # Resolve the map's TWO tileset slots:
        #   slot 0 (cells with high_byte = 0) → primary_mc_id / primary_variant
        #   slot 1 (cells with high_byte = 1) → slot1_mc_id   / slot1_variant
        #
        # Source priority:
        #   1. mc_overrides.json by_map entry with user_confirmed=True (user is GT)
        #   2. The engine parser (deterministic — mirrors FieldClass::LoadMapInfo)
        #   3. by_group / by_map fallback for legacy by-bucket heuristics
        primary_mc_id = primary_variant = None
        slot1_mc_id   = slot1_variant   = None
        if raw_chunk is None:
            raw_chunk = parsed.get("_raw_chunk", b"")
        try:
            group = int(str(parsed.get("_mpkh", "")).strip() or -1)
        except Exception:
            group = -1
        pack = parsed.get("_pack", -1)
        map_id = getattr(self, "_current_map_id", None)

        # Engine parse is cheap and always tried — gives us slot 1 too.
        engine_info = None
        if raw_chunk and len(raw_chunk) > 30:
            engine_info = parse_android_map_engine(raw_chunk)

        # Look up override entry (full record, not just primary)
        override_entry = None
        if (map_id is not None and group >= 0 and pack != -1):
            override_entry = self.data.mc_overrides().get("by_map", {}).get(
                map_key(group, pack, map_id))

        if override_entry and override_entry.get("user_confirmed"):
            # User is ground truth for slot 0; slot 1 falls back to engine.
            primary_mc_id = override_entry.get("mc_id")
            primary_variant = override_entry.get("variant", 0)
            if engine_info is not None:
                slot1_mc_id = engine_info["mc_id_slot1"]
                slot1_variant = engine_info["variant_slot1"]
        elif engine_info is not None:
            # Trust the engine for both slots
            primary_mc_id = engine_info["mc_id_slot0"]
            primary_variant = engine_info["variant_slot0"]
            slot1_mc_id = engine_info["mc_id_slot1"]
            slot1_variant = engine_info["variant_slot1"]
        elif (raw_chunk and len(raw_chunk) > 18
                and map_id is not None and group >= 0 and pack != -1):
            # Legacy by_group / by_map lookup (no engine result available)
            overrides = self.data.mc_overrides()
            mc_id, variant, _src = lookup_primary_mc(
                overrides, group, pack, map_id,
                raw_chunk[18], raw_chunk[5],
                default_mc_id=None, default_variant=None)
            if mc_id is not None:
                primary_mc_id = mc_id
                primary_variant = variant if variant is not None else 0

        self._render_context = {"map_key": parsed.get("_key"), "parsed": rendered_parsed,
                                "raw_parsed": parsed, "overrides": override}
        return helper._render_android_map(
            rendered_parsed, ts_cache,
            primary_mc_id=primary_mc_id,
            primary_variant=primary_variant,
            slot1_mc_id=slot1_mc_id,
            slot1_variant=slot1_variant, render_context=self._render_context)


class MapTab(TabBase):
    """Three persistent presentations with explicit cross-platform navigation."""
    LABEL = "Maps"
    MODES = (("android", "Android"), ("mobile", "Mobile"),
             ("android_mobile_ts", "Android with Mobile tilesets"))

    # Retain the existing headless preview adapter used by callers/tests.
    _collect_android_with_mobile_tilesets = MapView._collect_android_with_mobile_tilesets

    def __init__(self, parent, app, pairs_path=None):
        super().__init__(parent, app)
        from .linking import MapCatalogue, PairChoices
        self.catalogue = MapCatalogue()
        self.index = None
        self._generation = 0
        self._poll_job = None
        self._syncing = False
        self._last_android_mode = "android"
        self._tile_provider = None
        self._seam_checker = None
        self.choices = PairChoices(pairs_path or Path(__file__).resolve().parents[2] / "data/map_view_pairs.json")
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=(6, 2))
        self.link_selection = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Link map selection", variable=self.link_selection,
                        command=lambda: self.map_selected(self.active_view())).pack(side="left")
        self.match_button = ttk.Button(bar, text="Match Mobile ↔ Android…", command=self._open_candidates)
        self.match_button.pack(side="left", padx=8)
        ttk.Button(bar, text="Tile inspector…", command=lambda: self.inspector.open()).pack(side="left", padx=3)
        ttk.Button(bar, text="Seam checker…", command=self._open_seam_checker).pack(side="left", padx=3)
        ttk.Button(bar, text="Refresh maps / links", command=self.on_data_change).pack(side="left")
        self.link_status = ttk.Label(self, text="Choose a map.", anchor="w", wraplength=1100)
        self.link_status.pack(fill="x", padx=10, pady=(2, 6))
        self.bind("<Configure>", lambda event: self.link_status.configure(wraplength=max(300, event.width - 20)))
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.views = {}
        for mode, label in self.MODES:
            view = MapView(self.notebook, self, mode)
            self.views[mode] = view
            self.notebook.add(view, text=label)
        from .tile_inspector import LinkedTileInspector
        self.inspector = LinkedTileInspector(self)
        self.notebook.enable_traversal()
        self.notebook.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.bind("<Map>", lambda _e: self.after_idle(self._show_active))
        self.on_data_change()
        if not self.catalogue.android and self.catalogue.mobile:
            self.notebook.select(self.views["mobile"])

    def active_view(self):
        selected = self.notebook.select()
        return next((view for view in self.views.values() if str(view) == selected), None)

    def _open_seam_checker(self):
        if self._seam_checker is None:
            from .seam_checker import SeamChecker
            self._seam_checker = SeamChecker(self)
        self._seam_checker.open()

    def _show_active(self):
        view = self.active_view()
        if view is not None:
            view.ensure_rendered()

    def _tab_changed(self, _event=None):
        view = self.active_view()
        if view is None:
            return
        if view.mode != "mobile":
            self._last_android_mode = view.mode
        view.ensure_rendered()
        self.map_selected(view)

    def on_data_change(self):
        if not hasattr(self, "views"):
            return
        if self._seam_checker is not None:
            self._seam_checker.invalidate()
        from .linking import MapCatalogue, CounterpartIndex
        import queue
        import threading
        self._generation += 1
        self._tile_provider = None
        self.inspector.clear()
        generation = self._generation
        self.index = None
        self.catalogue = MapCatalogue.collect(self.data)
        for view in self.views.values():
            view.on_data_change()
        self.match_button.configure(state="disabled")
        self.link_status.configure(text="Indexing event and layout candidates… Android views already share map selection.")
        slots, paths = dict(self.data.sp_slots), dict(getattr(self.data, "sp_paths", {}))
        obb = dict(self.data.obb_files or {})
        catalogue, choices = self.catalogue, self.choices
        results = queue.SimpleQueue()

        def work():
            try:
                results.put((CounterpartIndex.build(catalogue, slots, paths, obb, choices), None))
            except Exception as exc:
                results.put((None, str(exc)))

        threading.Thread(target=work, daemon=True, name="map-counterparts").start()
        if self._poll_job:
            self.after_cancel(self._poll_job)

        def poll():
            self._poll_job = None
            if generation != self._generation:
                return
            try:
                index, error = results.get_nowait()
            except queue.Empty:
                self._poll_job = self.after(60, poll)
                return
            if error:
                # Manual browsing/pairing still works if optional analysis fails.
                index = CounterpartIndex(catalogue.records, choices=choices)
                index.warnings.append(error)
            self.index = index
            self.map_selected(self.active_view())

        self._poll_job = self.after(60, poll)

    def map_selected(self, view):
        if self._syncing or view is None:
            return
        key = view.selected_key()
        other_loaded = bool(self.catalogue.android if view.mode == "mobile" else self.catalogue.mobile)
        self.match_button.configure(state="normal" if key and other_loaded and self.index else "disabled")
        if key is None:
            self.link_status.configure(text="Choose a map. Search by map ID, chapter, location name or dimensions.")
            self.inspector.active_view_changed(view)
            return
        record = self.catalogue.records[key]
        if self.link_selection.get():
            self._syncing = True
            try:
                if view.mode != "mobile":
                    for mode in ("android", "android_mobile_ts"):
                        if mode != view.mode:
                            self.views[mode].select_key(key)
                preferred = self.index.preferred(key) if self.index else None
                if preferred:
                    targets = ("android", "android_mobile_ts") if view.mode == "mobile" else ("mobile",)
                    for mode in targets:
                        self.views[mode].select_key(preferred.key)
            finally:
                self._syncing = False
        if not self.index:
            text = "Indexing possible Mobile/Android counterparts…"
        else:
            candidates = self.index.candidates(key)
            preferred = self.index.preferred(key)
            if preferred:
                label = self.catalogue.records[preferred.key].label
                detail = " (layer alignment is limited)" if preferred.status == "reviewed pair" else " (navigation choice)"
                text = f"{preferred.status.capitalize()}{detail}: {label}"
            elif candidates:
                text = f"{len(candidates)} possible counterpart(s) — choose with Match Mobile ↔ Android. Candidates are unverified."
            elif other_loaded:
                text = "No supported candidate found. Match Mobile ↔ Android lets you browse and choose a counterpart."
            else:
                text = "Load the other platform's sources to link Mobile and Android maps."
            if self.index.warnings:
                text += f"  · {len(self.index.warnings)} source/analysis warning(s)."
            if self.choices.error:
                text += "  · Saved choices could not be read; originals are preserved."
        if not self.link_selection.get():
            text = "Selection linking is off. " + text
        self.link_status.configure(text=text)
        self.inspector.active_view_changed(view)

    def mobile_tile_provider(self):
        if self._tile_provider is None:
            from ..tilesets.substitution import mobile_tileset_provider
            self._tile_provider = mobile_tileset_provider(self.data, with_provenance=True,
                                                          use_bundled=False, use_approved=True)
        return self._tile_provider

    def link_pair(self, source_key, target_key, remember=False):
        left, right = self.catalogue.records[source_key], self.catalogue.records[target_key]
        self.choices.remember(left, right, persist=remember)
        mode = "mobile" if right.platform == "mobile" else self._last_android_mode
        self.views[mode].select_key(right.key)
        if right.platform == "android" and self.link_selection.get():
            for android_mode in ("android", "android_mobile_ts"):
                self.views[android_mode].select_key(right.key)
        self.notebook.select(self.views[mode])
        self._tab_changed()

    def _open_candidates(self):
        view = self.active_view()
        key = view.selected_key() if view else None
        if not key or not self.index:
            return
        record = self.catalogue.records[key]
        candidates = {c.key: c for c in self.index.candidates(key)}
        others = self.catalogue.android if record.platform == "mobile" else self.catalogue.mobile
        window = tk.Toplevel(self)
        window.title("Choose a corresponding map")
        window.geometry("1120x570")
        window.transient(self.winfo_toplevel())
        ttk.Label(window, text=f"From: {record.label}", wraplength=1060).pack(fill="x", padx=12, pady=8)
        ttk.Label(window, text="Event/layout matches are suggestions. Your choice links navigation; it does not confirm historical identity.",
                  wraplength=1060).pack(fill="x", padx=12)
        controls = ttk.Frame(window)
        controls.pack(fill="x", padx=12, pady=8)
        query = tk.StringVar()
        ttk.Label(controls, text="Search:").pack(side="left")
        entry = ttk.Entry(controls, textvariable=query, width=40)
        entry.pack(side="left", padx=5)
        show_all = tk.BooleanVar(value=not bool(candidates))
        ttk.Checkbutton(controls, text="Browse all maps", variable=show_all).pack(side="left", padx=10)
        count = ttk.Label(controls)
        count.pack(side="right")
        tree_frame = ttk.Frame(window)
        tree_frame.pack(fill="both", expand=True, padx=12)
        tree = ttk.Treeview(tree_frame, columns=("map", "status", "evidence"), show="headings", selectmode="browse")
        for name, title, width in (("map", "Map / source", 480), ("status", "Match status", 130),
                                   ("evidence", "Evidence", 420)):
            tree.heading(name, text=title)
            tree.column(name, width=width)
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        shown = {}

        def fill(*_):
            tree.delete(*tree.get_children())
            shown.clear()
            terms = query.get().casefold().split()
            ordered = sorted(others, key=lambda r: (r.key not in candidates, r.key))
            for other in ordered:
                if not show_all.get() and other.key not in candidates:
                    continue
                candidate = candidates.get(other.key)
                evidence = "; ".join(candidate.reasons) if candidate else "No automatic evidence; manual browsing"
                status = candidate.status if candidate else "unmatched"
                if all(term in (other.label + " " + other.key + " " + evidence).casefold() for term in terms):
                    item = tree.insert("", "end", values=(other.label, status, evidence))
                    shown[item] = other.key
            count.configure(text=f"{len(shown)} maps shown · {len(candidates)} candidates")

        query.trace_add("write", fill)
        show_all.trace_add("write", fill)
        bottom = ttk.Frame(window)
        bottom.pack(fill="x", padx=12, pady=12)
        remember = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom, text="Remember this pair for these source files", variable=remember).pack(side="left")

        def apply():
            selection = tree.selection()
            if not selection:
                return
            try:
                self.link_pair(key, shown[selection[0]], remember.get())
            except (OSError, ValueError) as exc:
                messagebox.showerror("Map pair", str(exc), parent=window)
                return
            window.destroy()

        ttk.Button(bottom, text="Link selected map", command=apply).pack(side="right", padx=5)
        ttk.Button(bottom, text="Cancel", command=window.destroy).pack(side="right")
        tree.bind("<Double-1>", lambda _e: apply())
        fill()
        window.grab_set()
        entry.focus_set()

    def destroy(self):
        self.inspector.close()
        self._generation += 1
        if self._poll_job:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        super().destroy()
