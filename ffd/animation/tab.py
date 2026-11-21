"""Auto-extracted from the legacy ``ffd_toolkit.py`` mega-module.

Imports below cover the full set of names the original file made
available at module scope. Unused imports are kept rather than pruned
so the relocated class body remains byte-for-byte identical to the
original code; we apply only light tidy (a module docstring and
consolidated import block).
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from ..gui_stub import (
    tk, ttk, filedialog, messagebox,
)
from ..constants import (
    CHARA_TABLE,
)
from ..images.ic import render_ic
from ..sprites.container import (
    parse_sprite_container,
)
from ..animation.parser import parse_field_anm, field_walk_entries
from ..animation import sprite_grid as _sg
from ..gui_core.base   import TabBase



# =============================================================================
# Animation Tab
# =============================================================================
class AnimationTab(TabBase):
    """
    Character sprite animation playback.

    Android:
      - field_anm.dat contains 63 generic field animations (idle, walk N/S/E/W,
        sit, talk, etc.) — each entry is a list of (src_x, src_y, w, h) frame
        rects.  Every frame stores tex_id=0 because the engine binds whichever
        fldchr*_*.png sheet the active character needs at runtime, then plays
        the universal animation against it.  So the tab has TWO pickers:
          - Sheet:     pick which fldchr*_*.png to render against
          - Animation: pick which of the 63 field_anm entries to play
      - Defaults: first fldchr sheet, first non-empty animation.

    Mobile:
      - chpk.dat contains character sheets with native palette variants.
      - Known member animations come from boot_data section 19; standard job
        battle animations come from btlanm bank 0 record 1. Native records keep
        their transforms, parts and durations. Exploratory cell slicing remains
        available for sheets whose animation ownership has not been established.
    """

    LABEL = "Animation"

    # Common Mobile cell-size candidates, ordered by likelihood for FFL
    # character sprites (16x16 is by far the most common on feature phones).
    _MOBILE_CELL_CANDIDATES = [
        (16, 16), (16, 24), (24, 16), (24, 24),
        (32, 32), (32, 24), (24, 32), (48, 48), (64, 64),
    ]

    def __init__(self, parent, data):
        super().__init__(parent, data)
        from ..services.graphics import GraphicsCatalog
        self._sheet_catalog = GraphicsCatalog(self.data)
        top = ttk.Frame(self); top.pack(fill="x", padx=6, pady=4)
        ttk.Label(top, text="Source:").pack(side="left")
        self.src_var = tk.StringVar(value="Android")
        for val in ("Android", "Mobile"):
            ttk.Radiobutton(top, text=val, variable=self.src_var, value=val,
                            command=self._reload).pack(side="left", padx=2)
        ttk.Label(top, text="  Sheet:").pack(side="left")
        self.sheet_combo = ttk.Combobox(top, state="readonly", width=26)
        self.sheet_combo.pack(side="left", padx=4)
        self.sheet_combo.bind("<<ComboboxSelected>>",
                              lambda e: self._on_sheet_change())
        # Android-only: which field_anm entry (0..62) — selects the set of
        # sub-animations available in the Animation picker.
        self.entry_lbl = ttk.Label(top, text="  Entry:")
        self.entry_lbl.pack(side="left")
        self.fa_entry_combo = ttk.Combobox(top, state="readonly", width=20)
        self.fa_entry_combo.pack(side="left", padx=4)
        self.fa_entry_combo.bind("<<ComboboxSelected>>",
                                  lambda e: self._on_fa_entry_change())
        ttk.Label(top, text="  Animation:").pack(side="left")
        self.entry_combo = ttk.Combobox(top, state="readonly", width=34)
        self.entry_combo.pack(side="left", padx=4)
        self.entry_combo.bind("<<ComboboxSelected>>",
                              lambda e: self._show_entry())
        self.note = ttk.Label(top, text="", foreground="#a00")
        self.note.pack(side="right")

        search_row = ttk.Frame(self)
        search_row.pack(fill="x", padx=6)
        ttk.Label(search_row, text="Find sheet (name / job / source / palette):").pack(side="left")
        self.sheet_filter = tk.StringVar()
        ttk.Entry(search_row, textvariable=self.sheet_filter).pack(side="left", fill="x", expand=True)
        self.sheet_filter.trace_add("write", lambda *_: self._filter_sheets())
        self.recorded_timing = tk.BooleanVar(value=True)
        ttk.Checkbutton(search_row, text="Recorded key durations", variable=self.recorded_timing).pack(side="left")
        ttk.Button(search_row, text="Frame PNG...", command=self._export_frame).pack(side="left", padx=3)
        ttk.Button(search_row, text="Animation strip...", command=self._export_strip).pack(side="left")

        # Mobile-only cell sizing row (hidden when source=Android).
        self.cell_row = ttk.Frame(self)
        self.cell_row.pack(fill="x", padx=6, pady=(0, 2))
        ttk.Label(self.cell_row, text="Mobile cell size:").pack(side="left")
        self.cw_var = tk.IntVar(value=16)
        self.ch_var = tk.IntVar(value=16)
        ttk.Label(self.cell_row, text=" w=").pack(side="left")
        ttk.Spinbox(self.cell_row, from_=4, to=128, textvariable=self.cw_var,
                    width=4,
                    command=self._on_cell_size_change).pack(side="left")
        ttk.Label(self.cell_row, text=" h=").pack(side="left")
        ttk.Spinbox(self.cell_row, from_=4, to=128, textvariable=self.ch_var,
                    width=4,
                    command=self._on_cell_size_change).pack(side="left")
        ttk.Label(self.cell_row, text="   Row filter:").pack(side="left",
                                                              padx=(12, 0))
        self.row_var = tk.StringVar(value="all")
        self.row_combo = ttk.Combobox(self.cell_row, state="readonly",
                                      width=18, textvariable=self.row_var,
                                      values=["all"])
        self.row_combo.pack(side="left", padx=4)
        self.row_combo.bind("<<ComboboxSelected>>",
                            lambda e: self._show_entry())

        sheet_frame = ttk.LabelFrame(
            self, text="Sprite sheet (frame regions overlaid)")
        sheet_frame.pack(fill="both", expand=True, padx=6, pady=2)
        self.sheet_canvas = tk.Canvas(sheet_frame, background="#222")
        self.sheet_canvas.grid(row=0,column=0,sticky="nsew")
        sx = ttk.Scrollbar(sheet_frame,orient="horizontal",command=self.sheet_canvas.xview)
        sy = ttk.Scrollbar(sheet_frame,orient="vertical",command=self.sheet_canvas.yview)
        self.sheet_canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        sx.grid(row=1,column=0,sticky="ew")
        sy.grid(row=0,column=1,sticky="ns")
        sheet_frame.columnconfigure(0,weight=1)
        sheet_frame.rowconfigure(0,weight=1)

        ctrl = ttk.Frame(self); ctrl.pack(fill="x", padx=6, pady=2)
        play_frame = ttk.LabelFrame(ctrl, text="Playback")
        play_frame.pack(side="left")
        self.btn_play = ttk.Button(play_frame, text="▶ Play",
                                   command=self._toggle_play)
        self.btn_play.grid(row=0, column=0, padx=2, pady=2)
        ttk.Button(play_frame, text="◄ Prev",
                   command=self._step_prev).grid(row=0, column=1, padx=2)
        ttk.Button(play_frame, text="Next ▶",
                   command=self._step_next).grid(row=0, column=2, padx=2)
        ttk.Label(play_frame, text="FPS:").grid(row=0, column=3, padx=(8, 0))
        self.fps_var = tk.IntVar(value=8)
        ttk.Spinbox(play_frame, from_=1, to=30, textvariable=self.fps_var,
                    width=4).grid(row=0, column=4)
        ttk.Label(play_frame, text="Zoom:").grid(row=0, column=5, padx=(8, 0))
        self.zoom_var = tk.IntVar(value=3)
        ttk.Spinbox(play_frame, from_=1, to=8, textvariable=self.zoom_var,
                    width=3,
                    command=self._on_zoom_change).grid(row=0, column=6)
        self.play_canvas = tk.Canvas(self, background="#222", height=128)
        self.play_canvas.pack(fill="x", padx=6, pady=2)
        self.frame_lbl = ttk.Label(self, text="Frame: -")
        self.frame_lbl.pack(anchor="w", padx=6)
        self.frame_info_lbl = ttk.Label(self, text="", font=("Courier", 8))
        self.frame_info_lbl.pack(anchor="w", padx=6)

        # ---- Object-override panel (FFSmith sprite_grid.json authoring) -----
        # Android-only.  Marks a field_anm sprite as an OBJECT (door/chest/
        # crystal) so FFSmith draws its real frame rect at a tile-relative
        # anchor instead of the hardcoded 48x48 character grid, and lets the
        # frame + anchor be hand-tuned with a live tile-aligned preview.  Writes
        # the override the baker merges (ffsmith_bake:_bake_sprite_geo).
        self.ovr_frame = ttk.LabelFrame(
            self, text="FFSmith object override — sprite_grid.json")
        body = ttk.Frame(self.ovr_frame); body.pack(fill="x", padx=4, pady=2)
        left = ttk.Frame(body); left.pack(side="left", fill="x", expand=True)

        r1 = ttk.Frame(left); r1.pack(fill="x", pady=1)
        self.ovr_is_object = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            r1, text="Treat as object (draw real frame, not the 48×48 grid)",
            variable=self.ovr_is_object,
            command=self._ovr_on_change).pack(side="left")
        self.ovr_img_lbl = ttk.Label(r1, text="img —", width=10)
        self.ovr_img_lbl.pack(side="right")

        self.ovr_fx = tk.IntVar(value=0); self.ovr_fy = tk.IntVar(value=0)
        self.ovr_fw = tk.IntVar(value=0); self.ovr_fh = tk.IntVar(value=0)
        self.ovr_px = tk.IntVar(value=0); self.ovr_py = tk.IntVar(value=0)
        r2 = ttk.Frame(left); r2.pack(fill="x", pady=1)
        ttk.Label(r2, text="Frame:").pack(side="left")
        for lbl, var in (("x", self.ovr_fx), ("y", self.ovr_fy),
                         ("w", self.ovr_fw), ("h", self.ovr_fh)):
            ttk.Label(r2, text=f" {lbl}").pack(side="left")
            ttk.Spinbox(r2, from_=-512, to=4096, width=5, textvariable=var,
                        command=self._ovr_on_change).pack(side="left")
        r3 = ttk.Frame(left); r3.pack(fill="x", pady=1)
        ttk.Label(r3, text="Anchor (px,py):").pack(side="left")
        for lbl, var in (("px", self.ovr_px), ("py", self.ovr_py)):
            ttk.Label(r3, text=f" {lbl}").pack(side="left")
            ttk.Spinbox(r3, from_=-512, to=512, width=5, textvariable=var,
                        command=self._ovr_on_change).pack(side="left")
        ttk.Label(r3, text="  (px=−w/2, py=−h centres a prop on the tile)",
                  foreground="#888").pack(side="left")
        # Live preview on any value change.
        for v in (self.ovr_fx, self.ovr_fy, self.ovr_fw, self.ovr_fh,
                  self.ovr_px, self.ovr_py):
            v.trace_add("write", lambda *a: self._ovr_on_change())

        r4 = ttk.Frame(left); r4.pack(fill="x", pady=2)
        ttk.Button(r4, text="Seed from field_anm",
                   command=self._ovr_seed).pack(side="left", padx=2)
        ttk.Button(r4, text="Use selected frame",
                   command=self._ovr_use_frame).pack(side="left", padx=2)
        ttk.Button(r4, text="Save",
                   command=self._ovr_save).pack(side="left", padx=8)
        ttk.Button(r4, text="Remove",
                   command=self._ovr_remove).pack(side="left", padx=2)

        r5 = ttk.Frame(left); r5.pack(fill="x", pady=1)
        ttk.Label(r5, text="File:").pack(side="left")
        self.ovr_path_var = tk.StringVar(value="")
        ttk.Entry(r5, textvariable=self.ovr_path_var).pack(
            side="left", fill="x", expand=True, padx=2)
        ttk.Button(r5, text="Browse…",
                   command=self._ovr_browse).pack(side="left")
        self.ovr_status = ttk.Label(left, text="", foreground="#080")
        self.ovr_status.pack(anchor="w")

        # Tile-aligned preview to the right of the controls.
        prev = ttk.Frame(body); prev.pack(side="right", padx=4)
        ttk.Label(prev, text="tile preview").pack()
        self.ovr_canvas = tk.Canvas(prev, width=384, height=384,
                                    background="#222", highlightthickness=0)
        self.ovr_canvas.pack()

        # State
        self.sheets = []          # list of (key, label, PIL.Image)
        # For Android: the 63 field_anm entries (each with sub_anims).
        # For Mobile: empty (we don't use this layer).
        self.fa_entries = []
        # 'entries' holds the list shown in the Animation combobox.
        #   Android: sub_anims of the currently picked fa_entry.
        #   Mobile:  generated sequences (all cells / per-row / ping-pong)
        #            based on the picked sheet and cell size.
        self.entries = []
        self.current_entry = None
        self.current_sheet = None
        self.current_frames = []  # list of PhotoImage (per visible frame)
        self.playing = False
        self._after_id = None
        self.frame_idx = 0
        self._sheet_photo = None
        # Override-panel state
        self._cur_fa_entry = None      # the picked field_anm entry dict
        self._cur_fa_index = -1        # its index == FFSmith sprite/img id
        self._ovr_path = None          # resolved sprite_grid.json path
        self._ovr_photo = None         # keep a ref so the preview isn't GC'd
        self._ovr_loading = False      # guard trace storms while setting vars
        self.request_refresh()

    def on_hide(self):
        if hasattr(self, "btn_play"):
            self._stop()

    def _filter_sheets(self):
        terms = self.sheet_filter.get().lower().split()
        labels = [label for _k,label,_im in self.sheets if all(t in label.lower() for t in terms)]
        self.sheet_combo.configure(values=labels)
        if labels and self.sheet_combo.get() not in labels:
            self.sheet_combo.set(labels[0])
            self._on_sheet_change()

    def _export_frame(self):
        if self.current_entry and self.current_sheet:
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".png", initialfile="animation_frame.png")
            if path:
                self._frame_image(self.current_entry, self.frame_idx).save(path)

    def _export_strip(self):
        if not self.current_entry or not self.current_sheet:
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".png", initialfile="animation_strip.png")
        if not path:
            return
        frames = [self._frame_image(self.current_entry,i) for i in range(min(128,len(self.current_entry.get("frames",[]))))]
        if frames:
            w,h = max(im.width for im in frames),max(im.height for im in frames)
            out = Image.new("RGBA",(w*min(8,len(frames)),h*((len(frames)+7)//8)))
            for i,im in enumerate(frames):
                out.alpha_composite(im,((i%8)*w,(i//8)*h))
            out.save(path)

    # ---- public hook -------------------------------------------------------
    def on_data_change(self):
        self._reload()

    # ---- main reload -------------------------------------------------------
    def _reload(self):
        self._stop()
        self.sheets = []
        self.fa_entries = []
        self.entries = []
        self.sheet_combo["values"] = []
        self.fa_entry_combo["values"] = []
        self.fa_entry_combo.set("")
        self.entry_combo["values"] = []
        self.sheet_canvas.delete("all")
        self.play_canvas.delete("all")
        self.frame_lbl.config(text="Frame: -")
        self.frame_info_lbl.config(text="")
        self.note.config(text="")
        self.current_entry = None
        self.current_sheet = None
        self.current_frames = []

        src = self.src_var.get()
        if src == "Android":
            # Show entry picker, hide Mobile-only cell-size row.
            self._set_widget_visibility(android=True)
            self._load_android()
        else:
            self._set_widget_visibility(android=False)
            self._load_mobile()

        # Populate sheet combobox
        sheet_labels = [lbl for (_k, lbl, _img) in self.sheets]
        self.sheet_combo["values"] = sheet_labels
        if sheet_labels:
            preferred = next((label for key,label,_im in self.sheets
                              if self._sheet_catalog.assets[key].metadata.get("entry",
                                 self._sheet_catalog.assets[key].metadata.get("model")) == 13),sheet_labels[0])
            self.sheet_combo.set(preferred)
            if src == "Mobile":
                self._on_sheet_change()

        if src == "Android":
            # Populate field_anm entry picker
            fa_labels = [fe["label"] for fe in self.fa_entries]
            self.fa_entry_combo["values"] = fa_labels
            if fa_labels:
                # Default to first non-empty entry (skipping anm 0 which is
                # the global "table of contents" entry with 0 frames)
                default_idx = next(
                    (i for i, fe in enumerate(self.fa_entries)
                     if fe.get("frames")),
                    0)
                self.fa_entry_combo.set(fa_labels[default_idx])
                self._populate_entries_from_fa(self.fa_entries[default_idx])
                self._cur_fa_entry = self.fa_entries[default_idx]
                self._cur_fa_index = self.fa_entries[default_idx].get("index", -1)
                self._ovr_sync_path()
                self._ovr_refresh_from_entry()

        # Populate animation combobox
        entry_labels = [e.get("label", f"Entry {i}")
                        for i, e in enumerate(self.entries)]
        self.entry_combo["values"] = entry_labels
        if entry_labels:
            # Mobile: default to "Row 0" (first directional walk cycle) to
            # show a coherent animation immediately.
            # Android: default to first multi-frame cycle.
            if src == "Mobile":
                default_lbl = next(
                    (l for l in entry_labels if l.startswith("Native")),
                    entry_labels[0])
                self.entry_combo.set(default_lbl)
            else:
                default_idx = 0
                for i, e in enumerate(self.entries):
                    sa = e.get("sub_anim")
                    if sa and sa.get("kind") == "cycle":
                        default_idx = i; break
                self.entry_combo.set(entry_labels[default_idx])

        if sheet_labels and entry_labels:
            self._show_entry()
        self._filter_sheets()

    def _set_widget_visibility(self, android: bool):
        """Show/hide Android-only and Mobile-only widgets based on source."""
        if android:
            # Entry picker visible
            try:
                self.entry_lbl.pack_info()
            except Exception:
                self.entry_lbl.pack(side="left",
                                    before=self.fa_entry_combo)
            try:
                self.fa_entry_combo.pack_info()
            except Exception:
                self.fa_entry_combo.pack(side="left", padx=4)
            try:
                self.cell_row.pack_forget()
            except Exception:
                pass
            # Object-override panel is Android-only (objects come from field_anm).
            try:
                self.ovr_frame.pack_info()
            except Exception:
                self.ovr_frame.pack(fill="x", padx=6, pady=4)
        else:
            # Hide Entry picker, show cell-size row
            try:
                self.ovr_frame.pack_forget()
            except Exception:
                pass
            try:
                self.entry_lbl.pack_forget()
            except Exception:
                pass
            try:
                self.fa_entry_combo.pack_forget()
            except Exception:
                pass
            try:
                self.cell_row.pack(fill="x", padx=6, pady=(0, 2),
                                   after=self.sheet_canvas.master)
            except Exception:
                self.cell_row.pack(fill="x", padx=6, pady=(0, 2))

    # ---- Android loader ----------------------------------------------------
    def _load_android(self):
        if not self.data.archives_loaded():
            self.note.config(
                text=".obb not loaded — Android animations need it.")
            return
        anm_blob = self.data.in_obb("field_anm.dat")
        if anm_blob is None:
            self.note.config(text="field_anm.dat not in .obb.")
            return
        try:
            anm_entries = parse_field_anm(anm_blob)
        except Exception as exc:
            self.note.config(text=f"field_anm.dat parse failed: {exc}")
            return

        self._sheet_catalog.build("characters", "android")
        for key, asset in self._sheet_catalog.assets.items():
            self.sheets.append((key, asset.label.replace("\n", " · "), None))

        if not self.sheets:
            self.note.config(
                text="field_anm.dat parsed but no fldchr*.png sheets in .obb.")
            return

        # Build field_anm entry list (63 entries).  Each entry has a flat
        # frame table (sub[1]) plus a list of decoded sub_anims (sub[2..5]).
        # The Animation combobox lists sub_anims of the picked entry.
        for i, fa in enumerate(anm_entries):
            n_frames = fa.get("n_frames", len(fa.get("frames", [])))
            n_subanims = len(fa.get("sub_anims", []))
            label = (f"entry {i:2d}  ({n_frames} frame"
                     f"{'s' if n_frames != 1 else ''}, "
                     f"{n_subanims} anim"
                     f"{'s' if n_subanims != 1 else ''})")
            self.fa_entries.append({
                "label": label, "frames": fa.get("frames", []),
                "sub_anims": fa.get("sub_anims", []), "index": i,
                "anm": fa,
            })

        total_subanims = sum(len(fe["sub_anims"]) for fe in self.fa_entries)
        self.note.config(
            text=f"{len(self.sheets)} fldchr sheets · "
                 f"{len(self.fa_entries)} field_anm entries · "
                 f"{total_subanims} sub-animations total")

    def _populate_entries_from_fa(self, fa_entry):
        """Given a field_anm entry, populate self.entries with its sub_anims
        plus a synthetic 'All frames (atlas)' entry that lists every unique
        frame in the entry — useful for inspecting the flat frame table."""
        self.entries = []
        # Canonical cardinal field-walk cycles first — these are the REAL walks
        # (rows=facing, cols=frame, Right=Left flipped). field_anm sub_anims do
        # not map to the cardinal walk, so they follow only for inspection.
        self.entries.extend(field_walk_entries())
        frames = fa_entry.get("frames", [])
        sub_anims = fa_entry.get("sub_anims", [])

        # Synthetic "atlas" view at the top — shows every frame
        if frames:
            self.entries.append({
                "label": f"(atlas)  all {len(frames)} unique frames",
                "frames": list(frames),
                "kind": "android_atlas",
                "fa_index": fa_entry.get("index", -1),
            })

        # Each sub_anim becomes a separate playable entry
        for sa in sub_anims:
            # Build the frame list in playback order using each keyframe's
            # frame rect (already resolved during parse_field_anm).
            playback = []
            for kf in sa.get("keyframes", []):
                fr = kf.get("frame")
                if fr is None:
                    continue
                # Pull duration/position into the frame dict so _show_frame
                # can display them.
                playback.append({
                    **fr,
                    "duration": kf.get("duration", 4),
                    "part_x": kf.get("part_x", 0),
                    "part_y": kf.get("part_y", 0),
                    "sprite_idx": kf.get("sprite_idx", -1),
                })
            self.entries.append({
                "label": sa.get("label", f"anm {sa.get('index', '?')}"),
                "frames": playback,
                "kind": "android_sub_anim",
                "sub_anim": sa,
                "fa_index": fa_entry.get("index", -1),
            })

    # ---- Mobile loader -----------------------------------------------------
    def _load_mobile(self):
        self._sheet_catalog.build("characters", "mobile")
        for key, asset in self._sheet_catalog.assets.items():
            self.sheets.append((key, asset.label.replace("\n", " · "), None))

        if not self.sheets:
            self.note.config(text="chpk.dat had no parseable entries.")
            return

        self.note.config(text=f"{len(self.sheets)} Mobile sheet/palette sources; native records where ownership is known")

    def _rebuild_mobile_entries(self):
        """Slice the current sheet into cells, producing N sequence entries:
        'all rows', 'row 0', 'row 1', ... plus a ping-pong walk cycle."""
        self.entries = []
        if not self.sheets:
            return
        # Determine which sheet to slice
        sel = self.sheet_combo.get()
        idx = next((i for i, (_k, lbl, _img) in enumerate(self.sheets)
                    if lbl == sel), 0)
        _key, _lbl, _ = self.sheets[idx]
        img = self._sheet_catalog.image(_key)
        asset = self._sheet_catalog.assets[_key]
        files = (getattr(self.data, "sp_slots", {}) or {}).get(asset.source) or {}
        if files:
            try:
                from ..services.graphics import native_character_sequences
                self.entries.extend(native_character_sequences(files,asset.metadata["entry"],
                                    asset.metadata.get("palette",0),img.size))
            except (ValueError, IndexError, KeyError) as exc:
                self.note.configure(text=f"Native animation unavailable: {exc}; exploratory slices remain available")
        cw = max(1, int(self.cw_var.get()))
        ch = max(1, int(self.ch_var.get()))
        cols = max(1, img.width // cw)
        rows = max(1, img.height // ch)

        def _row_frames(r):
            return [{"x": c * cw, "y": r * ch, "w": cw, "h": ch}
                    for c in range(cols)]

        # "All cells" sequence
        all_frames = []
        for r in range(rows):
            all_frames.extend(_row_frames(r))
        self.entries.append({
            "label": f"Exploratory all cells ({rows}×{cols})",
            "frames": all_frames, "kind": "mobile",
        })
        # Per-row sequences
        for r in range(rows):
            self.entries.append({
                "label": f"Row {r}  ({cols} frames)",
                "frames": _row_frames(r), "kind": "mobile",
            })
        # Ping-pong walk per row: frames 0..N-1..1 (typical 2-frame walk
        # rendered as A-B-A-B... by ping-ponging when N=2 collapses to the
        # natural alternation).
        for r in range(rows):
            base = _row_frames(r)
            if len(base) >= 2:
                pp = list(base) + list(reversed(base[1:-1])) if len(base) > 2 \
                    else list(base)
                self.entries.append({
                    "label": f"Row {r} ping-pong  ({len(pp)} frames)",
                    "frames": pp, "kind": "mobile",
                })
        # Update row-filter dropdown to mirror row count
        try:
            self.row_combo["values"] = (
                ["all"] + [f"row {r}" for r in range(rows)])
        except Exception:
            pass

    def _guess_mobile_cell_size(self, sheet_size_or_img):
        """
        Two-pass guess:
          1. CONTENT-BASED — if a PIL image is passed, scan the alpha
             channel for fully-transparent rows and columns.  The gap
             period reveals the actual cell size.  This is robust for
             16×24 character sprites that the naive divisor list would
             mis-fit as 16×16.
          2. DIVISOR-BASED fallback — only the sheet size was passed (or
             no alpha gaps detected); pick the first candidate from
             _MOBILE_CELL_CANDIDATES that divides cleanly.
        """
        # Accept either a (w,h) tuple or a PIL image
        if hasattr(sheet_size_or_img, "width"):
            img = sheet_size_or_img
            content_cw, content_ch = self._content_cell_size(img)
            if content_cw and content_ch:
                return content_cw, content_ch
            w, h = img.size
        else:
            w, h = sheet_size_or_img

        for cw, ch in self._MOBILE_CELL_CANDIDATES:
            if w % cw == 0 and h % ch == 0 and (w // cw) <= 16 and (h // ch) <= 16:
                return cw, ch
        for cw in (16, 24, 32, 48, 64):
            if w % cw == 0:
                return cw, cw
        return max(1, w), max(1, h)

    @staticmethod
    def _content_cell_size(img):
        """
        Inspect the RGBA sheet's alpha channel and find the dominant
        periodicity of (mostly-)transparent rows/columns — that's the cell
        grid pitch.  Returns (cw, ch) on success, or (None, None) if no
        clean vertical structure could be found.

        FF mobile chpk character sheets pack rows of sprites separated
        by a short transparent gap (typical: 16 px sprite content + 8 px
        gap = 24 px row pitch).  Columns are packed tight with no
        horizontal gap, so we only require *vertical* periodicity from
        the content; horizontal cell width is inferred from common
        divisors of the sheet width.
        """
        try:
            w, h = img.size
            if w < 8 or h < 8:
                return None, None
            alpha = img.split()[-1] if img.mode == "RGBA" else None
            if alpha is None:
                return None, None
            pix = alpha.load()
        except Exception:
            return None, None

        ALPHA_THRESHOLD = 8

        # row_gap[y] = True if (nearly) every pixel in this row is transparent.
        # We allow up to MAX_SOLID_IN_GAP solid pixels to forgive 1-2px
        # spillover from neighbouring sprites.
        MAX_SOLID_IN_GAP = max(2, w // 40)
        row_solid_count = [0] * h
        for y in range(h):
            n = 0
            for x in range(w):
                if pix[x, y] >= ALPHA_THRESHOLD:
                    n += 1
            row_solid_count[y] = n
        row_gap = [c <= MAX_SOLID_IN_GAP for c in row_solid_count]

        def find_v_period(total, candidates):
            best = None; best_score = 0.65
            for c in candidates:
                if c <= 0 or c > total or total % c != 0:
                    continue
                n_lines = total // c
                if n_lines < 2:
                    continue
                hits = 0
                for i in range(1, n_lines):
                    y = i * c
                    # Hit if exactly at gap, or within 2 px of one
                    for off in (0, -1, 1, -2, 2):
                        yy = y + off
                        if 0 <= yy < total and row_gap[yy]:
                            hits += 1; break
                score = hits / max(1, n_lines - 1)
                if score >= best_score:
                    best_score = score
                    best = c
            return best

        height_candidates = [48, 40, 32, 24, 16, 12, 8]
        ch = find_v_period(h, height_candidates)
        if ch is None:
            return None, None

        # Horizontal: tight-packed; just pick the first common cell width
        # that divides cleanly and gives a sensible cell aspect ratio.
        # Prefer cw close to ch (square or slightly portrait).
        width_candidates = [16, 24, 32, 48, 64]
        # Sort: prefer widths >= ch//2 and <= ch, then smaller, then larger.
        def cw_score(cw):
            if w % cw != 0:
                return 999
            ar = ch / cw
            # Most FFL chars have aspect ratio 1..1.5 (cw=16, ch=16..24)
            if 0.8 <= ar <= 2.0:
                return abs(ar - 1.5)
            return 5 + abs(ar - 1.5)
        cw = min(width_candidates, key=cw_score)
        if w % cw != 0:
            cw = None
        return cw, ch

    # ---- handlers ----------------------------------------------------------
    def _on_fa_entry_change(self):
        """User picked a different field_anm entry — repopulate the
        Animation picker with that entry's sub-animations."""
        if self.src_var.get() != "Android":
            return
        sel = self.fa_entry_combo.get()
        fe = next((f for f in self.fa_entries if f["label"] == sel), None)
        if fe is None:
            return
        self._cur_fa_entry = fe
        self._cur_fa_index = fe.get("index", -1)
        self._ovr_refresh_from_entry()
        self._populate_entries_from_fa(fe)
        labels = [e["label"] for e in self.entries]
        self.entry_combo["values"] = labels
        if labels:
            # Default to the first cycle (multi-frame anim) if any exist,
            # otherwise the atlas view.
            default_idx = 0
            for i, e in enumerate(self.entries):
                sa = e.get("sub_anim")
                if sa and sa.get("kind") == "cycle":
                    default_idx = i; break
            self.entry_combo.set(labels[default_idx])
            self._show_entry()

    def _on_sheet_change(self):
        if self.src_var.get() == "Mobile":
            # Re-derive cell size from the freshly picked sheet (content-based)
            sel = self.sheet_combo.get()
            idx = next((i for i, (_k, lbl, _img) in enumerate(self.sheets)
                        if lbl == sel), 0)
            _k, _lbl, _ = self.sheets[idx]
            img = self._sheet_catalog.image(_k)
            cw, ch = self._guess_mobile_cell_size(img)
            self.cw_var.set(cw); self.ch_var.set(ch)
            self._rebuild_mobile_entries()
            labels = [e["label"] for e in self.entries]
            self.entry_combo["values"] = labels
            if labels:
                # Default to Row 0 rather than "all cells" so the user
                # immediately sees a walk cycle instead of the whole sheet.
                default_lbl = next(
                    (l for l in labels if l.startswith("Native")),
                    labels[0])
                self.entry_combo.set(default_lbl)
        self._show_entry()

    def _on_cell_size_change(self):
        if self.src_var.get() != "Mobile":
            return
        # Preserve current entry selection if possible
        cur_label = self.entry_combo.get()
        self._rebuild_mobile_entries()
        labels = [e["label"] for e in self.entries]
        self.entry_combo["values"] = labels
        if cur_label in labels:
            self.entry_combo.set(cur_label)
        elif labels:
            self.entry_combo.set(labels[0])
        self._show_entry()

    def _on_zoom_change(self):
        # Rebuild scaled frame cache and redraw
        if self.current_entry is not None and self.current_sheet is not None:
            self._build_frame_cache(self.current_entry)
            self._show_frame()

    def _current_sheet_image(self):
        sel = self.sheet_combo.get()
        for (_k, lbl, img) in self.sheets:
            if lbl == sel:
                return self._sheet_catalog.image(_k)
        if self.sheets:
            return self._sheet_catalog.image(self.sheets[0][0])
        return None

    def _show_entry(self):
        if not self.entries:
            return
        sel = self.entry_combo.get()
        idx = next((i for i, e in enumerate(self.entries)
                    if e.get("label") == sel), None)
        if idx is None:
            return
        ent = self.entries[idx]
        self.current_entry = ent
        self.current_sheet = self._current_sheet_image()
        self.frame_idx = 0
        self._draw_sheet(ent)
        self._build_frame_cache(ent)
        self._show_frame()

    def _draw_sheet(self, ent):
        self.sheet_canvas.delete("all")
        sheet = self.current_sheet
        if sheet is None:
            self.sheet_canvas.create_text(60, 20, text="(no sheet image)",
                                          fill="#aaa")
            return
        max_w = max(4, self.sheet_canvas.winfo_width() or 600)
        max_h = max(4, self.sheet_canvas.winfo_height() or 400)
        scale = max(1,min(max_w//sheet.width,max_h//sheet.height,3))
        disp = sheet.resize(
            (max(1, int(sheet.width * scale)),
             max(1, int(sheet.height * scale))),
            resample=Image.NEAREST)
        from PIL import ImageTk as _ITk
        self._sheet_photo = _ITk.PhotoImage(disp, master=self)
        self.sheet_canvas.configure(scrollregion=(0,0,disp.width,disp.height))
        self.sheet_canvas.create_image(0, 0, anchor="nw",
                                       image=self._sheet_photo)
        for i, f in enumerate(ent.get("atlas_frames", ent.get("frames", []))):
            x0 = int(f.get("x", 0) * scale); y0 = int(f.get("y", 0) * scale)
            x1 = int((f.get("x", 0) + f.get("w", 0)) * scale)
            y1 = int((f.get("y", 0) + f.get("h", 0)) * scale)
            self.sheet_canvas.create_rectangle(
                x0, y0, x1, y1, outline="#ff0", width=1)

    def _build_frame_cache(self, ent):
        self.current_frames = []
        sheet = self.current_sheet
        if sheet is None:
            return
        zoom = max(1, int(self.zoom_var.get()))
        for i in range(len(ent.get("frames", []))):
            try:
                crop = self._frame_image(ent, i)
                disp = crop.resize((crop.width*zoom,crop.height*zoom), Image.Resampling.NEAREST)
                from PIL import ImageTk
                self.current_frames.append(ImageTk.PhotoImage(disp, master=self))
            except Exception:
                self.current_frames.append(None)

    def _frame_image(self, ent, index):
        sheet = self.current_sheet
        if ent.get("kind") == "mobile_native":
            from ..services.graphics import native_character_frame
            return native_character_frame(ent,sheet,index)
        f = ent["frames"][index]
        x = max(0,min(f.get("x",0),sheet.width-1))
        y = max(0,min(f.get("y",0),sheet.height-1))
        w = min(max(1,f.get("w",16)),sheet.width-x)
        h = min(max(1,f.get("h",16)),sheet.height-y)
        crop = sheet.crop((x,y,x+w,y+h))
        return crop.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if f.get("flip_h") else crop

    def _show_frame(self, idx=None):
        ent = self.current_entry
        if ent is None:
            return
        frames_data = ent.get("frames", [])
        if not frames_data:
            self.play_canvas.delete("all")
            self.play_canvas.create_text(60, 30, text="(no frames)",
                                         fill="#aaa")
            self.frame_lbl.config(text="Frame: -")
            return
        n = len(frames_data)
        if idx is None:
            idx = max(0, min(self.frame_idx, n - 1))
        self.frame_idx = idx % n
        if len(self.current_frames) != n:
            self._build_frame_cache(ent)
        self.play_canvas.delete("all")
        photo = (self.current_frames[self.frame_idx]
                 if self.current_frames else None)
        if photo is None:
            self.play_canvas.create_text(60, 30, text="(no frame)",
                                         fill="#aaa")
            self.frame_lbl.config(text="Frame: -")
            return
        # Centre the sprite horizontally in the play canvas
        cx = max(8, (self.play_canvas.winfo_width() or 400) // 2
                  - photo.width() // 2)
        self.play_canvas.create_image(cx, 8, anchor="nw", image=photo)
        f = frames_data[self.frame_idx]
        self.frame_lbl.config(text=f"Frame: {self.frame_idx + 1} / {n}")
        info_bits = [
            f"src=({f.get('x', 0)},{f.get('y', 0)})",
            f"size={f.get('w', 0)}x{f.get('h', 0)}",
        ]
        if "duration" in f:
            info_bits.append(f"duration={f['duration']} ticks")
        if ent.get("kind") == "mobile_native":
            info_bits = [ent["label"], f"duration={f.get('duration')} ticks", f"parts={f.get('parts')}",
                         f"loop={ent.get('loop_from')}..{ent.get('loop_to')}"]
        if "tex_id" in f:
            info_bits.insert(0, f"tex={f['tex_id']}")
        self.frame_info_lbl.config(text="  " + "   ".join(info_bits))

    def _toggle_play(self):
        if self.playing: self._stop()
        else: self._start()

    def _start(self):
        if not self.current_entry or not self.current_frames:
            return
        self.playing = True
        self.btn_play.config(text="Stop")
        self._schedule_tick()

    def _stop(self):
        self.playing = False; self.btn_play.config(text="▶ Play")
        if self._after_id:
            try: self.after_cancel(self._after_id)
            except Exception: pass
            self._after_id = None

    def _schedule_tick(self):
        try:
            fps = max(1,self.fps_var.get())
        except (ValueError,tk.TclError):
            fps = 8
        f = self.current_entry["frames"][self.frame_idx]
        duration = max(1,int(f.get("duration",1))) if self.recorded_timing.get() else 1
        self._after_id = self.after(max(1,int(1000*duration/fps)),self._tick)

    def _tick(self):
        self._after_id = None
        if not self.playing or not self.current_entry:
            return
        frames = self.current_entry.get("frames",[])
        if not frames:
            self._stop()
            return
        if self.current_entry.get("kind") == "mobile_native":
            from ..services.graphics import next_native_character_key
            nxt = next_native_character_key(self.current_entry,self.frame_idx)
            if nxt is None:
                self._stop()
                return
            self.frame_idx = nxt
        else:
            self.frame_idx = (self.frame_idx+1)%len(frames)
        self._show_frame()
        self._schedule_tick()

    def _step_prev(self):
        self._stop()
        frames_data = self.current_entry.get("frames", []) if self.current_entry else []
        if not frames_data: return
        self.frame_idx = (self.frame_idx - 1) % len(frames_data); self._show_frame()

    def _step_next(self):
        self._stop()
        frames_data = self.current_entry.get("frames", []) if self.current_entry else []
        if not frames_data: return
        self.frame_idx = (self.frame_idx + 1) % len(frames_data); self._show_frame()

    # ---- object-override panel (sprite_grid.json authoring) ----------------
    def _ovr_get_geo(self):
        """Read the panel widgets into a geo dict, or None while a field holds
        a partial value mid-type (IntVar.get() raises -> skip redraw)."""
        try:
            return {
                "isObject": 1 if self.ovr_is_object.get() else 0,
                "fx": int(self.ovr_fx.get()), "fy": int(self.ovr_fy.get()),
                "fw": int(self.ovr_fw.get()), "fh": int(self.ovr_fh.get()),
                "px": int(self.ovr_px.get()), "py": int(self.ovr_py.get()),
            }
        except Exception:
            return None

    def _ovr_set_geo(self, geo):
        """Push a geo dict into the panel widgets without triggering a redraw
        storm from the IntVar traces."""
        self._ovr_loading = True
        try:
            self.ovr_is_object.set(bool(geo.get("isObject", 0)))
            self.ovr_fx.set(int(geo.get("fx", 0))); self.ovr_fy.set(int(geo.get("fy", 0)))
            self.ovr_fw.set(int(geo.get("fw", 0))); self.ovr_fh.set(int(geo.get("fh", 0)))
            self.ovr_px.set(int(geo.get("px", 0))); self.ovr_py.set(int(geo.get("py", 0)))
        finally:
            self._ovr_loading = False
        self._ovr_redraw()

    def _ovr_on_change(self):
        if not self._ovr_loading:
            self._ovr_redraw()

    def _ovr_redraw(self):
        geo = self._ovr_get_geo()
        if geo is None:
            return
        sheet = self._current_sheet_image()
        try:
            img = _sg.render_tile_preview(sheet, geo, tile=48, pad=24, zoom=4)
            from PIL import ImageTk as _ITk
            self._ovr_photo = _ITk.PhotoImage(img)
            self.ovr_canvas.configure(width=img.width, height=img.height)
            self.ovr_canvas.delete("all")
            self.ovr_canvas.create_image(0, 0, anchor="nw", image=self._ovr_photo)
        except Exception:
            pass
        dx, dy, w, h = _sg.object_dest_rect(geo, 48)
        kind = "object → real frame" if geo["isObject"] else "character → 48×48 grid (geo ignored)"
        self.frame_info_lbl.config(
            text=f"  override: {kind}   dest(tile-local)=({dx},{dy}) {w}×{h}")

    def _ovr_refresh_from_entry(self):
        """Seed the panel from the picked field_anm entry, or from an existing
        saved override for this img id if one is present."""
        idx = self._cur_fa_index
        self.ovr_img_lbl.config(text=f"img {idx}" if idx >= 0 else "img —")
        seed = (_sg.seed_geo_from_fa_entry(self._cur_fa_entry)
                if self._cur_fa_entry else None) or {
                    "isObject": 0, "fx": 0, "fy": 0, "fw": 0, "fh": 0, "px": 0, "py": 0}
        ov = _sg.load_overrides(self._ovr_path) if self._ovr_path else {}
        geo = ov.get(idx, seed)
        self._ovr_set_geo(geo)
        if idx in ov:
            self.ovr_status.config(text=f"loaded existing override for img {idx}",
                                   foreground="#06c")
        else:
            self.ovr_status.config(text="")

    def _ovr_seed(self):
        """Reset frame+anchor to the field_anm seed (keeps the isObject flag)."""
        seed = _sg.seed_geo_from_fa_entry(self._cur_fa_entry) if self._cur_fa_entry else None
        if not seed:
            self.ovr_status.config(text="no field_anm frames to seed from",
                                   foreground="#a00")
            return
        seed["isObject"] = 1 if self.ovr_is_object.get() else 0
        self._ovr_set_geo(seed)
        self.ovr_status.config(text="seeded frame/anchor from field_anm",
                               foreground="#080")

    def _ovr_use_frame(self):
        """Copy the frame rect currently selected in the Animation preview into
        the override (keeps anchor + isObject)."""
        ent = self.current_entry
        frames = ent.get("frames", []) if ent else []
        if not frames:
            self.ovr_status.config(text="no frame selected", foreground="#a00")
            return
        f = frames[max(0, min(self.frame_idx, len(frames) - 1))]
        self._ovr_loading = True
        try:
            self.ovr_fx.set(int(f.get("x", 0))); self.ovr_fy.set(int(f.get("y", 0)))
            self.ovr_fw.set(int(f.get("w", 0))); self.ovr_fh.set(int(f.get("h", 0)))
        finally:
            self._ovr_loading = False
        self._ovr_redraw()
        self.ovr_status.config(
            text=f"frame ({f.get('x',0)},{f.get('y',0)}) "
                 f"{f.get('w',0)}×{f.get('h',0)} copied", foreground="#080")

    def _ovr_save(self):
        geo = self._ovr_get_geo()
        if geo is None or self._cur_fa_index < 0:
            self.ovr_status.config(text="nothing to save", foreground="#a00")
            return
        path = self.ovr_path_var.get().strip() or self._ovr_path
        if not path:
            self._ovr_browse()
            path = self.ovr_path_var.get().strip()
            if not path:
                return
        self._ovr_path = path
        try:
            ov = _sg.save_override(path, self._cur_fa_index, geo)
        except Exception as exc:
            self.ovr_status.config(text=f"save failed: {exc}", foreground="#a00")
            return
        self.ovr_status.config(
            text=f"saved img {self._cur_fa_index} → {len(ov)} override(s); "
                 f"re-bake to apply", foreground="#080")

    def _ovr_remove(self):
        path = self.ovr_path_var.get().strip() or self._ovr_path
        if not path or self._cur_fa_index < 0:
            self.ovr_status.config(text="no override file", foreground="#a00")
            return
        try:
            ov = _sg.remove_override(path, self._cur_fa_index)
        except Exception as exc:
            self.ovr_status.config(text=f"remove failed: {exc}", foreground="#a00")
            return
        self._ovr_refresh_from_entry()
        self.ovr_status.config(
            text=f"removed img {self._cur_fa_index}; {len(ov)} override(s) left",
            foreground="#080")

    def _ovr_browse(self):
        init = self._ovr_path or _sg.default_override_path(self.data.obb_path) or ""
        try:
            from pathlib import Path as _P
            initdir = str(_P(init).parent) if init else ""
            path = filedialog.asksaveasfilename(
                title="sprite_grid.json", defaultextension=".json",
                initialdir=initdir or None, initialfile="sprite_grid.json",
                filetypes=[("JSON", "*.json"), ("All", "*.*")])
        except Exception:
            path = ""
        if path:
            self._ovr_path = path
            self.ovr_path_var.set(path)

    def _ovr_sync_path(self):
        """Resolve the default sprite_grid.json path from the loaded obb."""
        if not self._ovr_path:
            self._ovr_path = _sg.default_override_path(self.data.obb_path)
        if self._ovr_path and not self.ovr_path_var.get().strip():
            self.ovr_path_var.set(self._ovr_path)


# =============================================================================
# Cross-Ref Tab
# =============================================================================
