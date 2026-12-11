"""Character Workshop mask review in the FFOracle workbench."""
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk

from ..gui_core.base import TabBase
from ..gui_stub import filedialog, tk, ttk
from .core import SCHEMA, review_candidate
from .inventory import load_source
from .mask_review import load_sheet, previews, write_review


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

    def __init__(self, parent, data):
        super().__init__(parent, data)
        self.report = self.report_path = self.sheet = self.candidate = None
        self.assets = self.visible_assets = self.frames = self.masks = []
        self.photos = []
        self.source = lru_cache(maxsize=1)(load_source)
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open census…", command=self.open_report).pack(side="left")
        ttk.Label(bar, text="Filter sheets").pack(side="left", padx=(12, 4))
        self.filter = tk.StringVar()
        ttk.Entry(bar, textvariable=self.filter, width=35).pack(side="left")
        self.filter.trace_add("write", self.filter_assets)
        self.asset_box = self._picker(self, self.select_asset)
        self.asset_box.pack(fill="x", padx=8)
        select = ttk.Frame(self, padding=8)
        select.pack(fill="x")
        ttk.Label(select, text="Frame").pack(side="left")
        self.frame_box = self._picker(select, self.select_frame, width=42)
        self.frame_box.pack(side="left", padx=(4, 12))
        ttk.Label(select, text="Mask").pack(side="left")
        self.mask_box = self._picker(select, self.select_mask, width=24)
        self.mask_box.pack(side="left", padx=4)
        self.evidence = tk.StringVar()
        ttk.Label(self, textvariable=self.evidence, wraplength=800).pack(anchor="w", padx=8)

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
        self.after_idle(self.open_default_census)

    def open_default_census(self):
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
        self.source.cache_clear()
        self.filter_assets()

    def filter_assets(self, *_):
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
        self.candidate = None
        self.save.configure(state="disabled")
        self.decision.set("")
        self.note.delete(0, "end")
        self.photos = []
        for pane in self.panes:
            pane.configure(image="")
        refs = self.frame.get("native_refs", []) if self.frame else []
        self.evidence.set(" · ".join(f"{r['member']} record {r['record']}, sprite {r['sprite']}" for r in refs)
                          or (self.asset["layout"]["evidence"] or "" if self.asset else ""))
        index = self.mask_box.current()
        if index < 0:
            self.status.set("No mask candidates for this selection." if self.asset else
                            "No matching sheets." if self.report else "Open a census to review masks.")
            return
        candidate = self.masks[index]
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
        self.save.configure(state="normal")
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
