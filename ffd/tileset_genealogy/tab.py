"""Workbench view over the unchanged, read-only genealogy CLI and reports."""
from __future__ import annotations

import json
from pathlib import Path
import threading

from PIL import Image

from ..gui_stub import tk, ttk, filedialog, messagebox, ScrolledText
from ..gui_core.base import TabBase
from ..gui_core.helpers import open_in_default_app
from ..gui_core.image_panel import ImagePanel
from ..tools_view.settings import PY_DIR, shared
from ..tools_view.widgets import LogPane, PathEntry, ProcessDriver, ScrollFrame
from .gui_model import MODES, ReportDocument, RunRequest, plan_run


MODE_HELP = {
    "inventory": "List available chapters, native palettes, sheets, cells and existing mapping evidence.",
    "analyze": "Find exact artwork across chapters, moved cells, sheet subsets and palette-pattern candidates.",
    "leave-one-out": "Hide a chapter from the donor corpus and measure genuine Mobile coverage and reconstruction needs.",
    "map-context": "Review map identities and coordinate evidence. Unconfirmed map pairs remain proposals.",
    "fuzzy": "Find possible redraws after Mobile exact and palette matches. Similarity scores require human review.",
    "assess-context": "Check a saved fuzzy report against current sources and independent map confirmations.",
}


def review_items(directory):
    """Read only PNGs inside an explicitly selected review directory."""
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise ValueError("Choose an existing review folder")
    index = directory / "index.json"
    records = json.loads(index.read_text(encoding="utf-8")) if index.is_file() else [
        {"file": p.name, "kind": "Review image"} for p in sorted(directory.glob("*.png"))]
    if not isinstance(records, list):
        raise ValueError("Review index must contain a list of images")
    result = []
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("file"), str):
            raise ValueError("Review index contains an invalid image record")
        relative = Path(record["file"])
        path = (directory / relative).resolve()
        if relative.is_absolute() or directory not in path.parents or path.suffix.lower() != ".png":
            raise ValueError("Review images must be PNG files inside the selected folder")
        if not path.is_file():
            raise ValueError(f"Review image is missing: {record['file']}")
        result.append((path, record))
    return result


class TilesetGenealogyTab(TabBase):
    LABEL = "Tileset Genealogy"
    WANTS_APP = True
    PAGE_SIZE = 250
    DETAIL_LIMIT = 180_000

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.app = app
        self.document = None
        self._plan = None
        self._closed = False
        self._after_ids = set()
        self._report_token = self._filter_token = self._detail_token = self._image_token = 0
        self._reference_token = 0
        self._active_project_signature = None
        self._cancelled = False
        self._scratchpads = []
        self._rows_cache = []
        self._page = 0
        self._visible_rows = {}
        self._review_items = {}
        self._build()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.on_data_change()

    def _build(self):
        heading = ttk.Frame(self, padding=(8, 6))
        heading.pack(fill="x")
        ttk.Label(heading, text="Tileset Genealogy", font=("TkDefaultFont", 12, "bold")).pack(anchor="w")
        ttk.Label(heading, text="Trace surviving Mobile artwork across chapters and compare Android evidence.").pack(anchor="w")
        ttk.Label(heading, text="Review candidates retain ambiguity and manual evidence. Android-derived pixels and reconstructed palettes keep their provenance.",
                  foreground="#805400", wraplength=1050, justify="left").pack(anchor="w", pady=(3, 0))
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.run_page = ttk.Frame(self.notebook)
        self.browse_page = ttk.Frame(self.notebook)
        self.review_page = ttk.Frame(self.notebook)
        self.log_page = ttk.Frame(self.notebook)
        for page, label in ((self.run_page, "Run analysis"), (self.browse_page, "Browse report"),
                            (self.review_page, "Visual reviews"), (self.log_page, "Run log")):
            self.notebook.add(page, text=label)
        self._build_run()
        self._build_browser()
        self._build_reviews()
        self.log = LogPane(self.log_page, height=16)
        self.log.pack(fill="both", expand=True)
        # Poll through our cancellable scheduler so closing this view cannot
        # leave Tcl callbacks or a worker process behind.
        class Scheduler:
            after = self._later
        self.driver = ProcessDriver(Scheduler(), self.log, self._on_running)

    def _build_run(self):
        bottom = ttk.Frame(self.run_page, padding=8)
        bottom.pack(side="bottom", fill="x")
        self.run_button = ttk.Button(bottom, text="Run analysis", command=self._run)
        self.run_button.pack(side="left")
        self.stop_button = ttk.Button(bottom, text="Stop", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=6)
        self.output_button = ttk.Button(bottom, text="Open output folder", command=self._open_output, state="disabled")
        self.output_button.pack(side="left")
        self.status_var = tk.StringVar(value="Choose sources and an analysis, or open a saved report.")
        ttk.Label(bottom, textvariable=self.status_var, wraplength=350).pack(side="left", padx=12)
        scroll = ScrollFrame(self.run_page)
        scroll.pack(fill="both", expand=True)
        form = ttk.Frame(scroll.inner, padding=8)
        form.pack(fill="x", expand=True)
        form.columnconfigure(1, weight=1)
        self.mode_var = tk.StringVar(value=dict(MODES)["analyze"])
        ttk.Label(form, text="Analysis").grid(row=0, column=0, sticky="w", padx=(0, 10))
        mode = ttk.Combobox(form, textvariable=self.mode_var, values=[label for _, label in MODES], state="readonly", width=46)
        mode.grid(row=0, column=1, sticky="ew")
        mode.bind("<<ComboboxSelected>>", self._mode_changed)
        self.mode_help = ttk.Label(form, wraplength=850, justify="left", foreground="#555")
        self.mode_help.grid(row=1, column=1, sticky="w", pady=(3, 10))
        self.source_var = tk.StringVar(value="Loaded project")
        ttk.Label(form, text="Sources").grid(row=2, column=0, sticky="w")
        sources = ttk.Frame(form)
        sources.grid(row=2, column=1, sticky="w")
        for label in ("Loaded project", "Choose files"):
            ttk.Radiobutton(sources, text=label, value=label, variable=self.source_var,
                            command=self._sources_changed).pack(side="left", padx=(0, 14))
        self.loaded_info = ttk.Label(form, text="", wraplength=850, justify="left")
        self.loaded_info.grid(row=3, column=1, sticky="w", pady=(3, 6))
        self.source_files = ttk.Frame(form)
        self.source_files.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.source_files.columnconfigure(1, weight=1)
        ttk.Label(self.source_files, text="Scratchpad folder").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.sp_dir = PathEntry(self.source_files, "dir", title="Mobile scratchpad folder")
        self.sp_dir.grid(row=0, column=1, sticky="ew", pady=3)
        picks = ttk.Frame(self.source_files)
        picks.grid(row=1, column=1, sticky="ew")
        ttk.Button(picks, text="Add .sp files…", command=self._add_scratchpads).pack(side="left")
        ttk.Button(picks, text="Clear selected files", command=self._clear_scratchpads).pack(side="left", padx=6)
        self.selected_info = ttk.Label(self.source_files, text="No individual files selected.", wraplength=850, justify="left")
        self.selected_info.grid(row=2, column=1, sticky="w", pady=(2, 5))
        ttk.Label(self.source_files, text="Android collection").grid(row=3, column=0, sticky="w")
        android_row = ttk.Frame(self.source_files)
        android_row.grid(row=3, column=1, sticky="ew")
        self.android = PathEntry(android_row, "file", title="Android OBB", filetypes=[("Android OBB", "*.obb"), ("All files", "*.*")])
        self.android.pack(side="left", fill="x", expand=True)
        ttk.Button(android_row, text="Folder…", command=self._android_folder).pack(side="left", padx=(5, 0))
        ttk.Label(self.source_files, text="Any available chapters are sufficient. Android is optional; original files are read from disk.",
                  foreground="#555", wraplength=850).grid(row=4, column=1, sticky="w", pady=(3, 10))
        ttk.Label(form, text="Output folder").grid(row=5, column=0, sticky="w")
        self.output = PathEntry(form, "dir", str(PY_DIR / "reports" / "tileset_genealogy" / "gui"), title="Genealogy output folder")
        self.output.grid(row=5, column=1, sticky="ew", pady=3)
        ttk.Label(form, text="Each run writes new JSON and Markdown files; existing reports are preserved.", foreground="#555").grid(row=6, column=1, sticky="w", pady=(0, 8))
        self.mode_options = ttk.Frame(form)
        self.mode_options.grid(row=7, column=0, columnspan=2, sticky="ew")
        self.mode_options.columnconfigure(1, weight=1)
        self.fuzzy_row = ttk.Frame(self.mode_options)
        self.fuzzy_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=3)
        ttk.Label(self.fuzzy_row, text="Saved fuzzy report", width=22).pack(side="left")
        self.fuzzy_report = PathEntry(self.fuzzy_row, "file", title="Saved fuzzy genealogy JSON", filetypes=[("JSON", "*.json")])
        self.fuzzy_report.pack(side="left", fill="x", expand=True)
        ttk.Button(self.fuzzy_row, text="Use opened report", command=self._use_fuzzy_report).pack(side="left", padx=(5, 0))
        self.map_row = ttk.Frame(self.mode_options)
        self.map_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=3)
        ttk.Label(self.map_row, text="Map confirmations", width=22).pack(side="left")
        self.map_pairs = PathEntry(self.map_row, "file", title="Optional reviewed map-pair JSON", filetypes=[("JSON", "*.json")])
        self.map_pairs.pack(side="left", fill="x", expand=True)
        self.chapter_row = ttk.Frame(self.mode_options)
        self.chapter_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=3)
        ttk.Label(self.chapter_row, text="Target chapter", width=22).pack(side="left")
        self.chapter_var = tk.StringVar()
        self.chapter_box = ttk.Combobox(self.chapter_row, textvariable=self.chapter_var, width=34)
        self.chapter_box.pack(side="left")
        ttk.Label(self.chapter_row, text="Blank = all; use the original filename stem.", foreground="#555").pack(side="left", padx=8)
        self.mobile_only_var = tk.BooleanVar(value=False)
        self.mobile_only_check = ttk.Checkbutton(self.mode_options, text="Mobile donors only", variable=self.mobile_only_var)
        self.mobile_only_check.grid(row=3, column=1, sticky="w", pady=3)
        self.exact_only_var = tk.BooleanVar(value=False)
        self.exact_only_check = ttk.Checkbutton(self.mode_options, text="Exact pixels only (omit palette-pattern analysis)", variable=self.exact_only_var)
        self.exact_only_check.grid(row=4, column=1, sticky="w", pady=3)
        self.review_row = ttk.Frame(self.mode_options)
        self.review_row.grid(row=5, column=1, sticky="w", pady=3)
        self.review_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(self.review_row, text="Generate visual review images", variable=self.review_var).pack(side="left")
        self.review_limit_var = tk.IntVar(value=8)
        ttk.Spinbox(self.review_row, from_=0, to=100, textvariable=self.review_limit_var, width=5).pack(side="left", padx=8)
        ttk.Label(self.review_row, text="maximum pages per review kind", foreground="#555").pack(side="left")
        self._mode_changed()
        self._sources_changed()

    def _build_browser(self):
        bar = ttk.Frame(self.browse_page, padding=6)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open report…", command=self._choose_report).pack(side="left")
        self.report_label = ttk.Label(bar, text="No report open", wraplength=900)
        self.report_label.pack(side="left", padx=10)
        body = ttk.Panedwindow(self.browse_page, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, padding=6)
        body.add(left, weight=2)
        self.section_var = tk.StringVar()
        self.section_box = ttk.Combobox(left, textvariable=self.section_var, state="readonly")
        self.section_box.pack(fill="x")
        self.section_box.bind("<<ComboboxSelected>>", lambda _: self._show_rows())
        self.filter_var = tk.StringVar()
        search = ttk.Frame(left)
        search.pack(fill="x", pady=4)
        ttk.Label(search, text="Filter").pack(side="left")
        ttk.Entry(search, textvariable=self.filter_var).pack(side="left", fill="x", expand=True, padx=(5, 0))
        self.filter_var.trace_add("write", self._filter_changed)
        pager = ttk.Frame(left)
        pager.pack(side="bottom", fill="x", pady=4)
        ttk.Button(pager, text="‹", width=3, command=lambda: self._change_page(-1)).pack(side="left")
        ttk.Button(pager, text="›", width=3, command=lambda: self._change_page(1)).pack(side="left", padx=4)
        self.pages_var = tk.StringVar()
        ttk.Label(pager, textvariable=self.pages_var).pack(side="left")
        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, columns=("item", "status"), show="headings", selectmode="browse")
        self.tree.heading("item", text="Item / source")
        self.tree.column("item", width=330, minwidth=140)
        self.tree.heading("status", text="Status / confidence")
        self.tree.column("status", width=170, minwidth=80)
        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        hb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sb.set, xscrollcommand=hb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self._select_row)
        right = ttk.Notebook(body)
        body.add(right, weight=3)
        details = ttk.Frame(right)
        overview = ttk.Frame(right)
        right.add(details, text="Evidence and provenance")
        right.add(overview, text="Report summary")
        links = ttk.Frame(details, padding=4)
        links.pack(fill="x")
        self.reference_var = tk.StringVar()
        ttk.Entry(links, textvariable=self.reference_var).pack(side="left", fill="x", expand=True)
        ttk.Button(links, text="Find linked ID", command=self._find_reference).pack(side="left", padx=(4, 0))
        self.detail_text = ScrolledText(details, wrap="word", font=("Consolas", 10), state="disabled")
        self.detail_text.pack(fill="both", expand=True)
        self.summary_text = ScrolledText(overview, wrap="word", state="disabled")
        self.summary_text.pack(fill="both", expand=True)

    def _build_reviews(self):
        bar = ttk.Frame(self.review_page, padding=6)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open review folder…", command=self._choose_reviews).pack(side="left")
        self.review_label = ttk.Label(bar, text="Optional images generated alongside an analysis", wraplength=900)
        self.review_label.pack(side="left", padx=10)
        pw = ttk.Panedwindow(self.review_page, orient="horizontal")
        pw.pack(fill="both", expand=True)
        left = ttk.Frame(pw)
        pw.add(left, weight=1)
        self.review_tree = ttk.Treeview(left, show="tree", selectmode="browse")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.review_tree.yview)
        self.review_tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.review_tree.pack(fill="both", expand=True)
        self.review_tree.bind("<<TreeviewSelect>>", self._select_review)
        self.image_panel = ImagePanel(pw)
        pw.add(self.image_panel, weight=4)

    def _mode(self):
        return next(command for command, label in MODES if label == self.mode_var.get())

    def _mode_changed(self, _event=None):
        mode = self._mode()
        self.mode_help.configure(text=MODE_HELP[mode])
        for widget, visible in ((self.fuzzy_row, mode == "assess-context"),
                                (self.map_row, mode in ("map-context", "assess-context")),
                                (self.chapter_row, mode == "leave-one-out"),
                                (self.mobile_only_check, mode in ("leave-one-out", "fuzzy")),
                                (self.exact_only_check, mode in ("inventory", "analyze")),
                                (self.review_row, mode != "leave-one-out")):
            widget.grid() if visible else widget.grid_remove()

    def _sources_changed(self):
        self.source_files.grid() if self.source_var.get() == "Choose files" else self.source_files.grid_remove()

    def _project_signature(self):
        return (tuple((slot, str(path), id(self.data.sp_slots.get(slot)))
                      for slot, path in self.data.sp_paths.items() if path),
                str(self.data.obb_path), id(self.data.obb_files))

    def on_data_change(self):
        if not hasattr(self, "loaded_info") or self._closed:
            return
        paths = [(slot, path) for slot, path in self.data.sp_paths.items() if path]
        android = self.data.obb_path
        self.loaded_info.configure(text=(f"Loaded project: {len(paths)} Mobile chapters; "
            + ("Android collection loaded." if android else "no Android collection.")
            + ("\n" + ", ".join(f"{slot}: {Path(path).name}" for slot, path in paths) if paths else "")))
        self.chapter_box.configure(values=[Path(path).stem for _, path in paths])
        if self._active_project_signature is not None and self._active_project_signature != self._project_signature():
            self._stop()
            self.status_var.set("Stopped: loaded source files changed. Run again with the current project.")

    def _add_scratchpads(self):
        paths = filedialog.askopenfilenames(parent=self, title="Mobile scratchpads", filetypes=[("Scratchpads", "*.sp")])
        for path in paths:
            if path not in self._scratchpads:
                self._scratchpads.append(path)
        self.selected_info.configure(text="\n".join(self._scratchpads) or "No individual files selected.")

    def _clear_scratchpads(self):
        self._scratchpads.clear()
        self.selected_info.configure(text="No individual files selected.")

    def _android_folder(self):
        path = filedialog.askdirectory(parent=self, title="Decoded Android asset folder")
        if path:
            self.android.set(path)

    def _request(self):
        project = self.source_var.get() == "Loaded project"
        scratchpads = (tuple((slot, str(path)) for slot, path in self.data.sp_paths.items() if path)
                       if project else tuple((None, path) for path in self._scratchpads))
        return RunRequest(mode=self._mode(), scratchpads=scratchpads,
            sp_dir="" if project else self.sp_dir.get(),
            android=str(self.data.obb_path or "") if project else self.android.get(),
            output_dir=self.output.get(), fuzzy_report=self.fuzzy_report.get(), map_pairs=self.map_pairs.get(),
            chapter=self.chapter_var.get().strip(), review=self.review_var.get(),
            mobile_only=self.mobile_only_var.get(), exact_only=self.exact_only_var.get(),
            review_limit=self.review_limit_var.get())

    def _run(self):
        if self.driver.running:
            return
        try:
            plan = plan_run(self._request())
            plan.output_dir.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showerror("Check analysis options", str(exc), parent=self)
            return
        self._cancelled = False
        self._plan = plan
        self._active_project_signature = self._project_signature() if self.source_var.get() == "Loaded project" else None
        self.log.clear()
        started = self.driver.start(plan.command, env=shared().env(), on_done=self._run_done)
        if not started:
            self._active_project_signature = None
            self.status_var.set("Could not start the analyzer. See Run log.")
            self.notebook.select(self.log_page)
        else:
            self.output_button.configure(state="normal")

    def _on_running(self, running):
        self.run_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        if running:
            self.status_var.set("Analysis running in the background. Results will open when complete.")

    def _stop(self):
        self._cancelled = True
        self.driver.stop()
        self.status_var.set("Stopping analysis; incomplete output will not be opened.")

    def _run_done(self, code):
        self._active_project_signature = None
        if self._cancelled:
            self.status_var.set("Analysis stopped. Existing reports are available in the output folder.")
        elif code:
            self.status_var.set("Analysis failed. See Run log for the source or option error.")
            self.notebook.select(self.log_page)
        else:
            self.status_var.set("Analysis complete. Loading report…")
            self._load_report(self._plan.report_path)
            if self._plan.review_dir:
                self._load_reviews(self._plan.review_dir)

    def _open_output(self):
        if self._plan:
            open_in_default_app(str(self._plan.output_dir))

    def _use_fuzzy_report(self):
        if self.document and self.document.report.get("mode") == "fuzzy":
            self.fuzzy_report.set(str(self._document_path))
        else:
            messagebox.showinfo("Open a fuzzy report", "Open a saved fuzzy analysis in Browse report first.", parent=self)

    def _choose_report(self):
        path = filedialog.askopenfilename(parent=self, title="Genealogy report", filetypes=[("Genealogy JSON", "*.json")])
        if path:
            self._load_report(path)

    def _load_report(self, path):
        self._report_token += 1
        token = self._report_token
        path = Path(path).resolve()
        self.report_label.configure(text="Loading " + str(path))
        def done(document, error):
            if token != self._report_token:
                return
            if error is None:
                self._document_path = path
            self._document_ready(document, error)
        self._background(lambda: ReportDocument.load(path), done)

    @staticmethod
    def _text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _document_ready(self, document, error):
        if error is not None:
            self.report_label.configure(text="Report could not be opened")
            self.status_var.set("Report could not be opened; the previous report is retained.")
            messagebox.showerror("Could not open genealogy report", str(error), parent=self)
            return
        self.document = document
        self._detail_token += 1
        self._reference_token += 1
        self._visible_rows.clear()
        self.tree.delete(*self.tree.get_children())
        self.report_label.configure(text=str(self._document_path))
        self._text(self.summary_text, document.summary_text)
        self._text(self.detail_text, "Select an item to inspect its recorded evidence, ambiguity and provenance.\nPaste a referenced ID above to find its record.")
        self.section_box.configure(values=list(document.sections))
        self.section_var.set(next(iter(document.sections), ""))
        self.filter_var.set("")
        self._show_rows()
        self.notebook.select(self.browse_page)
        self.status_var.set("Report loaded. Results are paginated; filter by chapter, cell, ID or evidence.")
        if document.report.get("mode") == "fuzzy":
            self.fuzzy_report.set(str(self._document_path))

    def _filter_changed(self, *_):
        self._filter_token += 1
        token = self._filter_token
        self._later(250, lambda: self._show_rows() if token == self._filter_token else None)

    def _show_rows(self):
        if not self.document or not self.section_var.get():
            return
        self._filter_token += 1
        token = self._filter_token
        document, section, query = self.document, self.section_var.get(), self.filter_var.get().strip()
        self.pages_var.set("Filtering…")
        def done(rows, error):
            if token != self._filter_token or document is not self.document:
                return
            if error is not None:
                self.pages_var.set("Could not read this section")
                self._text(self.detail_text, str(error))
                return
            self._rows_cache, self._page = rows, 0
            self._render_page()
        self._background(lambda: document.rows(section, query), done)

    def _render_page(self):
        self._detail_token += 1
        self.tree.delete(*self.tree.get_children())
        self._visible_rows.clear()
        start = self._page * self.PAGE_SIZE
        for index, row in enumerate(self._rows_cache[start:start + self.PAGE_SIZE]):
            key = str(index)
            self._visible_rows[key] = row
            self.tree.insert("", "end", iid=key, values=(row.label, row.status))
        total = len(self._rows_cache)
        self.pages_var.set(f"{start + 1 if total else 0}–{min(start + self.PAGE_SIZE, total)} of {total:,}")
        self._text(self.detail_text, "Select an item to inspect its evidence and provenance.")

    def _change_page(self, amount):
        last = max(0, (len(self._rows_cache) - 1) // self.PAGE_SIZE)
        self._page = max(0, min(last, self._page + amount))
        self._render_page()

    def _select_row(self, _event=None):
        selected = self.tree.selection()
        row = self._visible_rows.get(selected[0]) if selected else None
        if row is None:
            return
        self._detail_token += 1
        token = self._detail_token
        document = self.document
        self.reference_var.set(row.detail.get("id") or row.key)
        self._text(self.detail_text, "Loading evidence…")
        def work():
            detail = json.dumps(row.detail, ensure_ascii=False, indent=2)
            if len(detail) > self.DETAIL_LIMIT:
                detail = detail[:self.DETAIL_LIMIT] + "\n\n[Display shortened. The complete evidence remains in the saved JSON report.]"
            return f"{row.label}\n{row.status}\n\n" + detail
        def done(detail, error):
            if token == self._detail_token and document is self.document:
                self._text(self.detail_text, str(error) if error else detail)
        self._background(work, done)

    def _find_reference(self):
        if not self.document or not self.reference_var.get().strip():
            return
        document, query = self.document, self.reference_var.get().strip()
        self._reference_token += 1
        token, filter_token = self._reference_token, self._filter_token
        selected = self.tree.selection()
        current = self._visible_rows.get(selected[0]) if selected else None
        chapter = current.detail.get("target_chapter") if current else None
        def work():
            return document.find(query, target_chapter=chapter)
        def done(found, error):
            if (document is not self.document or token != self._reference_token
                    or filter_token != self._filter_token or query != self.reference_var.get().strip()):
                return
            if error:
                messagebox.showerror("Could not find record", str(error), parent=self)
            elif found:
                self._filter_token += 1
                section = found[0][0]
                rows = [row for name, row in found if name == section]
                self.section_var.set(section)
                self.filter_var.set(query)
                self._filter_token += 1
                self._rows_cache, self._page = rows, 0
                self._render_page()
                if len(rows) == 1:
                    self.tree.selection_set("0")
                self.status_var.set(f"Found {len(rows)} linked record(s) in {section}. Chapter-specific donor evidence is retained.")
            else:
                messagebox.showinfo("Record not found", "No record with this exact ID exists in the opened report. It may be a reference to another report.", parent=self)
        self._background(work, done)

    def _choose_reviews(self):
        path = filedialog.askdirectory(parent=self, title="Genealogy review images")
        if path:
            self._load_reviews(path)

    def _load_reviews(self, directory):
        self._image_token += 1
        token = self._image_token
        def done(items, error):
            if token != self._image_token:
                return
            if error:
                messagebox.showerror("Could not open review images", str(error), parent=self)
                return
            self._review_items.clear()
            self.review_tree.delete(*self.review_tree.get_children())
            self.image_panel.show(None)
            self.review_label.configure(text=str(directory) + (" — no images generated" if not items else ""))
            for index, (path, record) in enumerate(items):
                key = str(index)
                self._review_items[key] = (path, record)
                self.review_tree.insert("", "end", iid=key, text=path.name)
            if items:
                self.review_tree.selection_set("0")
        self._background(lambda: review_items(directory), done)

    def _select_review(self, _event=None):
        selected = self.review_tree.selection()
        item = self._review_items.get(selected[0]) if selected else None
        if not item:
            return
        self._image_token += 1
        token = self._image_token
        path, record = item
        def work():
            with Image.open(path) as image:
                return image.convert("RGBA")
        def done(image, error):
            if token != self._image_token:
                return
            if error:
                self.image_panel.show(None)
                messagebox.showerror("Could not open review image", str(error), parent=self)
            else:
                self.image_panel.show(image, record.get("status") or record.get("kind") or path.name)
        self._background(work, done)

    def _later(self, delay, callback):
        if self._closed:
            return None
        handle = None
        def invoke():
            self._after_ids.discard(handle)
            if not self._closed:
                callback()
        handle = self.after(delay, invoke)
        self._after_ids.add(handle)
        return handle

    def _background(self, work, done):
        result = {}
        def run():
            try:
                result["value"] = work()
            except Exception as exc:
                result["error"] = exc
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        def poll():
            if thread.is_alive():
                self._later(60, poll)
            else:
                done(result.get("value"), result.get("error"))
        self._later(30, poll)

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        self._closed = True
        self.driver.on_done = self.driver.on_state = None
        self.driver.stop()
        for handle in self._after_ids:
            self.after_cancel(handle)
        self._after_ids.clear()
        listeners = getattr(self.data, "_listeners", [])
        if self.on_data_change in listeners:
            listeners.remove(self.on_data_change)
