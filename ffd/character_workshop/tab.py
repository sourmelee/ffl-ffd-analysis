"""Character Workshop mask review in the FFOracle workbench."""
import json
from functools import lru_cache
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from PIL import Image, ImageDraw, ImageTk

from ..gui_core.base import TabBase
from ..gui_stub import filedialog, tk, ttk
from .core import SCHEMA, review_candidate
from .inventory import load_source
from .mask_review import load_sheet, previews, write_review
from .reconstruction import rank_composites
from .review_queue import DEFAULT_CATALOG, DEFAULT_REVIEWS, MaskReviewQueue, read_decisions


QUEUE_MODES = {"Mobile targets": "mobile", "Android donors": "android"}
REVIEW_FILTERS = {"Pending": "pending", "Accepted": "accept", "Rejected": "reject",
                  "Needs changes": "needs_changes", "Conflicts": "conflict", "All masks": None}


def default_census(directory):
    explicit = directory / "character_workshop_census.json"
    if explicit.is_file():
        return explicit
    for pattern in ("character_workshop_native_census_*.json", "character_workshop_census_v1_*.json"):
        if matches := sorted(directory.glob(pattern)):
            return matches[-1]
    return None


def asset_label(asset):
    prov = asset["provenance"]
    label = f"{prov['platform']} | {Path(prov['source']).name} | {prov['member']}"
    if "entry" in prov:
        label += f" {prov['entry']} · palette {prov['palette']}"
    return f"{label} | {asset['layout']['status']} | {asset['id'][:8]}"


class CharacterWorkshopTab(TabBase):
    LABEL = "Character Workshop"
    PAGE_SIZE = 32

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.report = self.report_path = self.sheet = self.candidate = None
        self.asset = self.queue = self.queue_item = None
        self.review_dir = DEFAULT_REVIEWS
        self.queue_rows = []
        self.queue_index = 0
        self.rank_job = None
        self.rank_poll = None
        self.assets = self.visible_assets = self.frames = self.masks = []
        self.photos = []
        self.source = lru_cache(maxsize=1)(load_source)
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Character Creator…", command=self.open_creator).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Open census…", command=self.open_report).pack(side="left")
        ttk.Button(bar, text="Component library…", command=self.open_components).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Party poses…", command=self.open_poses).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Custom bodies…", command=self.open_bodies).pack(side="left", padx=(6, 0))
        self.mode = self._picker(bar, self.change_mode, width=17)
        self._set_choices(self.mode, ("Browse sheets", *QUEUE_MODES))
        self.mode.pack(side="left", padx=(8, 0))
        ttk.Label(bar, text="Filter sheets").pack(side="left", padx=(12, 4))
        self.filter = tk.StringVar()
        ttk.Entry(bar, textvariable=self.filter, width=35).pack(side="left")
        self.filter.trace_add("write", self.filter_assets)
        self.queue_panel = ttk.Frame(self, padding=(8, 2))
        controls = ttk.Frame(self.queue_panel)
        controls.pack(fill="x")
        self.review_filter = self._picker(controls, self.refresh_queue, width=15)
        self._set_choices(self.review_filter, tuple(REVIEW_FILTERS))
        self.review_filter.pack(side="left")
        ttk.Button(controls, text="Review folder…", command=self.choose_review_dir).pack(side="left", padx=4)
        ttk.Button(controls, text="Reload decisions", command=self.reload_queue).pack(side="left")
        self.rank_button = ttk.Button(controls, text="Rank reviewed masks…", command=self.run_ranking)
        self.rank_button.pack(side="left", padx=4)
        self.related = ttk.Button(controls, text="Find counterpart", command=self.jump_to_counterpart)
        self.related.pack(side="right")
        table = ttk.Frame(self.queue_panel)
        table.pack(fill="x", pady=4)
        self.queue_list = ttk.Treeview(table, columns=("mask", "state", "hint"), show="headings",
                                       height=6, selectmode="browse")
        for column, title, size in (("mask", "Sheet and frame", 535), ("state", "Decision", 110),
                                    ("hint", "Outline hint", 110)):
            self.queue_list.heading(column, text=title)
            self.queue_list.column(column, width=size, stretch=column == "mask")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.queue_list.yview)
        self.queue_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.queue_list.pack(side="left", fill="x", expand=True)
        self.queue_list.bind("<<TreeviewSelect>>", self.select_queue_row)
        paging = ttk.Frame(self.queue_panel)
        paging.pack(fill="x")
        self.previous = ttk.Button(paging, text="Previous page", command=lambda: self.move_page(-1))
        self.previous.pack(side="left")
        self.next = ttk.Button(paging, text="Next page", command=lambda: self.move_page(1))
        self.next.pack(side="left", padx=4)
        self.queue_summary = tk.StringVar()
        ttk.Label(paging, textvariable=self.queue_summary).pack(side="left", padx=4)
        self.queue_folder = tk.StringVar()
        ttk.Label(self.queue_panel, textvariable=self.queue_folder, wraplength=850).pack(anchor="w")
        self.asset_box = self._picker(self, self.select_asset)
        self.asset_box.pack(fill="x", padx=8)
        select = ttk.Frame(self, padding=8)
        self.sheet_controls = select
        select.pack(fill="x")
        ttk.Label(select, text="Frame").pack(side="left")
        self.frame_box = self._picker(select, self.select_frame, width=42)
        self.frame_box.pack(side="left", padx=(4, 12))
        ttk.Label(select, text="Mask").pack(side="left")
        self.mask_box = self._picker(select, self.select_mask, width=24)
        self.mask_box.pack(side="left", padx=4)
        self.evidence = tk.StringVar()
        self.evidence_label = ttk.Label(self, textvariable=self.evidence, wraplength=800)
        self.evidence_label.pack(anchor="w", padx=8)

        strip = ttk.Frame(self, padding=8)
        strip.pack(fill="both", expand=True)
        self.panes = []
        for column, title in enumerate(("Source frame", "Mask overlay", "Isolated pixels")):
            pane = ttk.LabelFrame(strip, text=title, padding=6)
            strip.columnconfigure(column, weight=1, uniform="preview")
            pane.grid(row=0, column=column, sticky="nsew", padx=3)
            label = ttk.Label(pane, anchor="center")
            label.pack(fill="both", expand=True)
            self.panes.append(label)
        strip.rowconfigure(0, weight=1)

        form = ttk.Frame(self, padding=8)
        form.pack(fill="x")
        for label, column in (("Reviewer", 0), ("Decision", 1), ("Rationale", 2)):
            ttk.Label(form, text=label).grid(row=0, column=column, sticky="w")
        self.reviewer = ttk.Entry(form, width=22)
        self.reviewer.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.decision = ttk.Combobox(form, state="readonly", width=16,
                                    values=("accept", "reject", "needs_changes"))
        self.decision.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        self.note = ttk.Entry(form)
        self.note.grid(row=1, column=2, sticky="ew", padx=(0, 8))
        form.columnconfigure(2, weight=1)
        self.save = ttk.Button(form, text="Save review…", state="disabled", command=self.save_review)
        self.save.grid(row=1, column=3)
        self.status = tk.StringVar(value="Open a Character Workshop census JSON to review masks.")
        ttk.Label(self, textvariable=self.status, wraplength=850).pack(anchor="w", padx=8, pady=(0, 6))
        self.open_census_job = self.after_idle(self.open_default_census)

    def open_components(self):
        from .component_view import ComponentView
        ComponentView(self, self._display)

    def open_poses(self):
        from .pose_view import PoseView
        PoseView(self, self._display)

    def open_bodies(self):
        from .body_editor import BodyEditor
        BodyEditor(self)

    def open_creator(self):
        from .body_editor import FILE_ERRORS
        from .creator_view import CreatorView

        try:
            CreatorView(self, reference_context=lambda: (self.report, self.report_path))
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot open the Character Creator. {exc}")

    def destroy(self):
        for job in (self.open_census_job, self.rank_poll):
            if job:
                self.after_cancel(job)
        super().destroy()

    def open_default_census(self):
        self.open_census_job = None
        if self.report is None:
            path = default_census(Path(__file__).resolve().parents[2] / "local")
            if path:
                self.read_report(path)

    @staticmethod
    def _picker(parent, action, **kwargs):
        combo = ttk.Combobox(parent, state="readonly", **kwargs)
        combo.bind("<<ComboboxSelected>>", action)
        return combo

    @staticmethod
    def _set_choices(combo, labels):
        combo.configure(values=labels)
        combo.set("")
        if labels:
            combo.current(0)

    def open_report(self):
        name = filedialog.askopenfilename(parent=self, filetypes=[("Census JSON", "*.json")])
        if name:
            self.read_report(name)

    def read_report(self, name):
        try:
            with Path(name).open(encoding="utf-8") as stream:
                report = json.load(stream)
            if report.get("schema") != SCHEMA:
                raise ValueError("Choose a Character Workshop census JSON.")
            assets = sorted(((asset_label(asset), asset) for asset in report["assets"]),
                            key=lambda item: item[0])
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            self.status.set(f"Cannot open census: {exc}")
            return
        self.report, self.report_path, self.assets = report, name, assets
        self.queue = self.queue_item = None
        self.source.cache_clear()
        self.change_mode()

    def change_mode(self, _event=None):
        if self.mode.get() not in QUEUE_MODES:
            self.queue_panel.pack_forget()
            self.asset_box.pack(fill="x", padx=8, before=self.evidence_label)
            self.sheet_controls.pack(fill="x", before=self.evidence_label)
            self.queue_item = None
            self.filter_assets()
            return
        self.asset_box.pack_forget()
        self.sheet_controls.pack_forget()
        self.queue_panel.pack(fill="x", before=self.evidence_label)
        if self.report and self.queue is None:
            try:
                self.queue = MaskReviewQueue(self.report, self.report_path)
                self.queue.load(self.review_dir)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.queue = None
                self.refresh_queue()
                self.status.set(f"Cannot build queue: {exc}")
                return
        self.refresh_queue()

    def choose_review_dir(self):
        name = filedialog.askdirectory(parent=self, mustexist=True)
        if name:
            self.review_dir = Path(name).resolve()
            self.reload_queue()

    def reload_queue(self):
        if self.queue:
            try:
                self.queue.load(self.review_dir)
            except OSError as exc:
                self.status.set(f"Cannot read review folder: {exc}")
                return
        self.refresh_queue()

    def refresh_queue(self, _event=None, *, index=0, key=None):
        if not self.queue:
            self.queue_rows = []
            self.render_queue(0)
            self.rank_button.configure(state="disabled")
            return
        self.rank_button.configure(state="normal" if self.rank_job is None else "disabled")
        platform = QUEUE_MODES[self.mode.get()]
        state = REVIEW_FILTERS[self.review_filter.get()]
        needle = self.filter.get().strip().casefold()
        entries = self.queue.items[platform]
        self.queue_rows = [item for item in entries if (state is None or self.queue.state(item) == state)
                           and (not needle or needle in asset_label(item.asset).casefold())]
        if key:
            index = next((i for i, item in enumerate(self.queue_rows) if item.key == key), 0)
        skipped = (len(self.queue.errors) + sum(count for key, count in self.queue.gaps.items()
                                                if key != "conflicting_masks"))
        self.queue_folder.set(f"Review folder: {self.review_dir}" +
                              (f" · {skipped:,} files or decisions skipped" if skipped else ""))
        self.render_queue(index)

    def render_queue(self, index):
        self.queue_list.delete(*self.queue_list.get_children())
        self.queue_index = max(0, min(index, len(self.queue_rows)-1))
        first = self.queue_index // self.PAGE_SIZE * self.PAGE_SIZE
        last = min(len(self.queue_rows), first+self.PAGE_SIZE)
        for i in range(first, last):
            item = self.queue_rows[i]
            label = f"{asset_label(item.asset)} · frame {item.mask['frame']} · {item.mask['pixel_count']} px"
            self.queue_list.insert("", "end", iid=str(i), values=(
                label, self.queue.state(item).replace("_", " "),
                "Counterpart" if self.queue.has_counterpart(item) else ""))
        self.previous.configure(state="normal" if first > 0 else "disabled")
        self.next.configure(state="normal" if last < len(self.queue_rows) else "disabled")
        self.queue_summary.set(f"{first+1:,}–{last:,} of {len(self.queue_rows):,} masks" if last else "0 masks")
        if last:
            iid = str(self.queue_index)
            self.queue_list.selection_set(iid)
            self.queue_list.focus(iid)
            self.queue_list.see(iid)
        self.select_queue_row()

    def move_page(self, direction):
        first = self.queue_index // self.PAGE_SIZE * self.PAGE_SIZE
        self.render_queue(first + direction * self.PAGE_SIZE)

    def select_queue_row(self, _event=None):
        selected = self.queue_list.selection()
        if not selected:
            self.queue_item = None
            self.asset = self.sheet = None
            self.related.configure(state="disabled")
            self._show_mask(None, None)
            return
        index = int(selected[0])
        item = self.queue_rows[index]
        if _event is not None and item is self.queue_item:
            return
        self.queue_index, self.queue_item = index, item
        if self.asset is not item.asset:
            self.sheet = None
        self.asset = item.asset
        self.related.configure(state="normal" if self.queue.has_counterpart(item) else "disabled")
        frame = self.asset["layout"]["frames"][item.mask["frame"]]
        self._show_mask(frame, item.mask)

    def jump_to_counterpart(self):
        if self.queue_item is None:
            return
        options = self.queue.counterparts(self.queue_item)
        if options:
            item = next((row for row in options if self.queue.state(row) == "pending"), options[0])
            self.mode.set("Android donors" if item.platform == "android" else "Mobile targets")
            self.review_filter.set("All masks")
            self.filter.set("")
            self.refresh_queue(key=item.key)

    def run_ranking(self):
        if not self.queue or self.rank_job is not None:
            return
        output = filedialog.asksaveasfilename(
            parent=self, initialdir=Path(self.report_path).parent, initialfile="reconstruction.json",
            defaultextension=".json", filetypes=[("Ranking JSON", "*.json")])
        if not output:
            return
        output = Path(output).resolve()
        if output.exists() or output.is_relative_to(self.review_dir.resolve()):
            self.status.set("Choose a new ranking file outside the mask decisions folder.")
            return
        report, report_path, review_dir = self.report, self.report_path, self.review_dir
        results = Queue()
        self.rank_job = results
        self.rank_button.configure(state="disabled")
        self.status.set("Ranking saved mask decisions…")

        def rank():
            try:
                decisions, errors = read_decisions(review_dir)
                result = rank_composites(report, decisions, catalog=DEFAULT_CATALOG)
                result.update(review_file_errors=errors, review_inputs=len(decisions))
                write_review(output, report_path, report, result)
                results.put(result)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                results.put(str(exc))

        Thread(target=rank, daemon=True).start()
        self.rank_poll = self.after(150, self._ranking_finished, output)

    def _ranking_finished(self, output):
        self.rank_poll = None
        try:
            result = self.rank_job.get_nowait()
        except Empty:
            self.rank_poll = self.after(150, self._ranking_finished, output)
            return
        self.rank_job = None
        self.rank_button.configure(state="normal" if self.queue else "disabled")
        if isinstance(result, str):
            self.status.set(f"Cannot rank masks: {result}")
            return
        proposals = sum(len(row["candidates"]) for row in result["targets"])
        targets = result["counts"].get("pending_candidate_review", 0)
        self.status.set(f"{proposals:,} proposals across {targets:,} Mobile sheets · saved {output.name}")

    def filter_assets(self, *_):
        if self.mode.get() in QUEUE_MODES:
            self.refresh_queue()
            return
        needle = self.filter.get().strip().casefold()
        self.visible_assets = [(label, asset) for label, asset in self.assets if needle in label.casefold()]
        self._set_choices(self.asset_box, [label for label, _ in self.visible_assets])
        self.select_asset()

    def select_asset(self, _event=None):
        index = self.asset_box.current()
        self.asset = self.visible_assets[index][1] if index >= 0 else None
        self.frames = self.asset["layout"]["frames"] if self.asset else []
        self.sheet = None
        self._set_choices(self.frame_box, [f"{f['index']} | {', '.join(map(str, f['rect']))}" for f in self.frames])
        self.select_frame()

    def select_frame(self, _event=None):
        index = self.frame_box.current()
        self.frame = self.frames[index] if index >= 0 else None
        self.masks = ([c for c in self.asset["candidates"] if c["frame"] == self.frame["index"]]
                      if self.frame else [])
        self._set_choices(self.mask_box, [f"{i+1} | {c['pixel_count']} pixels"
                                         for i, c in enumerate(self.masks)])
        self.select_mask()

    def select_mask(self, _event=None):
        index = self.mask_box.current()
        self._show_mask(self.frame, self.masks[index] if index >= 0 else None)

    def _show_mask(self, frame, candidate):
        self.candidate = None
        self.save.configure(state="disabled")
        self.decision.set("")
        self.note.delete(0, "end")
        self.photos = []
        for pane in self.panes:
            pane.configure(image="")
        refs = frame.get("native_refs", []) if frame else []
        self.evidence.set(" · ".join(f"{r['member']} record {r['record']}, sprite {r['sprite']}" for r in refs)
                          or (self.asset["layout"]["evidence"] or "" if self.asset else ""))
        if candidate is None:
            self.status.set("No masks match this queue filter." if self.mode.get() in QUEUE_MODES and self.queue else
                            "No mask candidates for this selection." if self.asset else
                            "No matching sheets." if self.report else "Open a census to review masks.")
            return
        try:
            if self.sheet is None:
                # Older reports used fewer layout members in the directory hash.
                self.sheet = load_sheet(self.asset, self.source, check_source="layout_coverage" in self.report)
            frames = previews(self.sheet, candidate)
            for pane, frame in zip(self.panes, frames):
                photo = ImageTk.PhotoImage(self._display(frame), master=self)
                self.photos.append(photo)
                pane.configure(image=photo)
        except (ValueError, IndexError, KeyError, OSError, TypeError) as exc:
            self.status.set(f"Cannot preview mask: {exc}")
            return
        self.candidate = candidate
        if self.queue_item:
            state = self.queue.state(self.queue_item)
            hint = " · Possible outline counterpart" if self.queue.has_counterpart(self.queue_item) else ""
            self.save.configure(text="Save and advance", state="normal" if state == "pending" else "disabled")
            self.status.set(f"{state.replace('_', ' ').capitalize()} · mask {candidate['id'][:12]}{hint}")
        else:
            self.save.configure(text="Save review…", state="normal")
            self.status.set(f"{len(self.visible_assets):,} matching sheets · candidate {candidate['id'][:12]}")

    @staticmethod
    def _display(frame):
        scale = max(1, min(10, 168 // max(frame.size)))
        frame = frame.resize((frame.width*scale, frame.height*scale), Image.Resampling.NEAREST)
        frame.thumbnail((168, 168), Image.Resampling.NEAREST)
        background = Image.new("RGBA", frame.size, "#dce1e7")
        draw = ImageDraw.Draw(background)
        for y in range(0, frame.height, 8):
            for x in range(0, frame.width, 8):
                if (y//8 + x//8) % 2:
                    draw.rectangle((x, y, x+7, y+7), fill="#aeb8c4")
        return Image.alpha_composite(background, frame)

    def save_review(self):
        if not self.candidate:
            return
        try:
            if self.queue_item:
                load_sheet(self.asset, check_source="layout_coverage" in self.report)
                path = self.queue.save(self.review_dir, self.queue_item, self.decision.get(),
                                       self.reviewer.get(), self.note.get())
                self.refresh_queue(index=self.queue_index)
                self.status.set(f"Saved {path.name[:17]}… · {self.status.get()}")
                return
            review = review_candidate(self.report, self.candidate["id"], self.decision.get(),
                                      self.reviewer.get(), self.note.get())
            output = filedialog.asksaveasfilename(parent=self, defaultextension=".json",
                                                   filetypes=[("Review JSON", "*.json")])
            if output:
                # The preview uses a source snapshot. Confirm the current input
                # before attaching a decision so edits during review are visible.
                load_sheet(self.asset, check_source="layout_coverage" in self.report)
                write_review(output, self.report_path, self.report, review)
                self.status.set(f"Saved review to {Path(output).name}")
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.status.set(f"Cannot save review: {exc}")
