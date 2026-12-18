"""Source-reference review launched from the Character Creator."""
from functools import lru_cache
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps

from ..gui_stub import ImageTk, filedialog, tk, ttk
from .body_editor import FILE_ERRORS
from .inventory import load_source
from .mask_review import frame_and_mask, load_sheet
from .source_references import DECISIONS, LOCAL, ROLES, ReferenceIndex


class SourceReferenceView(tk.Toplevel):
    PAGE_SIZE = 70

    def __init__(self, parent, display, *, report=None, path=None):
        super().__init__(parent)
        self.title("Character Creator · Source references")
        self.geometry("990x650")
        self.display = display
        self.index = self.appearance = self.sheet = self.candidate = None
        self.rows, self.masks, self.photos = [], [], []
        self.page = 0
        self.source = lru_cache(maxsize=1)(load_source)

        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open native census…", command=self.open).pack(side="left")
        ttk.Button(bar, text="Reload reviews", command=self.reload).pack(side="left", padx=4)
        self.role = self._picker(bar, ("All types", *ROLES.values()), self.refresh, width=19)
        self.platform = self._picker(bar, ("All platforms", "Mobile", "Android"), self.refresh, width=13)
        self.state = self._picker(bar, ("All decisions", "pending", *DECISIONS, "conflict"), self.refresh, width=15)
        for box in (self.role, self.platform, self.state):
            box.pack(side="left", padx=(0, 4))
        ttk.Label(bar, text="Search").pack(side="left", padx=4)
        self.query = tk.StringVar()
        ttk.Entry(bar, textvariable=self.query).pack(side="left", fill="x", expand=True)
        self.query.trace_add("write", self.refresh)

        panel = ttk.Frame(self, padding=(8, 0))
        panel.pack(fill="x")
        self.results = ttk.Treeview(panel, columns=("source", "role", "masks"), show="headings", height=7,
                                    selectmode="browse")
        for key, title, size in (("source", "Source appearance", 520), ("role", "Binding", 145),
                                 ("masks", "Masks", 70)):
            self.results.column(key, width=size, stretch=key == "source")
            self.results.heading(key, text=title)
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.results.yview)
        self.results.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.results.pack(fill="x", expand=True)
        self.results.bind("<<TreeviewSelect>>", self.select)

        controls = ttk.Frame(self, padding=8)
        controls.pack(fill="x")
        from ..recreation.remaster_view import open_review
        ttk.Button(controls, text="External sheets…", command=lambda: open_review(self)).pack(side="left")
        ttk.Button(controls, text="Previous", command=lambda: self.show_page(self.page - 1)).pack(side="left")
        ttk.Button(controls, text="Next", command=lambda: self.show_page(self.page + 1)).pack(side="left", padx=4)
        self.summary = tk.StringVar()
        ttk.Label(controls, textvariable=self.summary).pack(side="left", padx=5)
        self.frame = self._picker(controls, (), self.select_frame, width=23)
        self.mask = self._picker(controls, (), self.preview, width=25)
        self.mask.pack(side="right")
        ttk.Label(controls, text="Mask").pack(side="right", padx=(8, 4))
        self.frame.pack(side="right")
        ttk.Label(controls, text="Frame").pack(side="right", padx=4)

        self.evidence = tk.StringVar()
        ttk.Label(self, textvariable=self.evidence, wraplength=950).pack(fill="x", padx=8)
        self.preview_panel = ttk.LabelFrame(self, text="Source frame and mask outline", padding=8)
        self.preview_panel.pack(fill="both", expand=True, padx=8, pady=5)
        self.preview_image = ttk.Label(self.preview_panel, anchor="center")
        self.preview_image.pack(fill="both", expand=True)

        form = ttk.Frame(self, padding=8)
        form.pack(fill="x")
        for column, title in enumerate(("Reviewer", "Decision", "Rationale")):
            ttk.Label(form, text=title).grid(row=0, column=column, sticky="w")
        self.reviewer = ttk.Entry(form, width=22)
        self.decision = self._picker(form, DECISIONS, lambda _event: None, width=15)
        self.decision.set("")
        self.note = ttk.Entry(form)
        self.save_button = ttk.Button(form, text="Save reference review", state="disabled", command=self.save)
        for column, control in enumerate((self.reviewer, self.decision, self.note, self.save_button)):
            control.grid(row=1, column=column, sticky="ew", padx=(0, 5))
        form.columnconfigure(2, weight=1)
        self.status = tk.StringVar(value="Open a native census to review source references.")
        ttk.Label(self, textvariable=self.status, wraplength=935).pack(fill="x", padx=8, pady=(0, 8))
        if report is not None:
            self.set_report(report, path)

    @staticmethod
    def _picker(parent, values, callback, *, width):
        box = ttk.Combobox(parent, values=values, state="readonly", width=width)
        box.bind("<<ComboboxSelected>>", callback)
        if values:
            box.current(0)
        return box

    def open(self):
        name = filedialog.askopenfilename(parent=self, initialdir=LOCAL,
                                          filetypes=[("Native census JSON", "*.json")])
        if name:
            try:
                path = Path(name)
                with path.open(encoding="utf-8") as file:
                    self.set_report(json.load(file), path)
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot open census. {exc}")

    def set_report(self, report, path):
        try:
            self.index = ReferenceIndex(report, path)
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot open census. {exc}")
            return
        self.source.cache_clear()
        self.refresh()

    def reload(self):
        if self.index:
            self.index.reload()
            self.source.cache_clear()
            self.refresh()
            gaps = self.index.invalid + len(self.index.file_errors)
            if gaps:
                self.status.set(f"Reloaded reviews. {gaps} stale or unreadable records.")

    def refresh(self, *_):
        if not self.index:
            return
        role = {label: key for key, label in ROLES.items()}.get(self.role.get(), "")
        platform = self.platform.get().lower() if self.platform.current() else ""
        state = self.state.get() if self.state.current() else ""
        self.rows = list(self.index.search(self.query.get(), role=role, platform=platform, state=state))
        self.show_page(0)

    def show_page(self, page):
        self.page = min(max(0, page), max(0, len(self.rows) - 1) // self.PAGE_SIZE)
        start = self.page*self.PAGE_SIZE
        visible = self.rows[start:start+self.PAGE_SIZE]
        self.results.delete(*self.results.get_children())
        for row in visible:
            self.results.insert("", "end", iid=row.key, values=(row.label, ROLES[row.role], len(row.masks)))
        self.summary.set(f"{start + 1}–{start + len(visible)} of {len(self.rows):,}" if visible else "0 appearances")
        self.select()

    def select(self, _event=None):
        keys = self.results.selection()
        self.appearance = self.index.appearances[keys[0]] if keys else None
        self.sheet = None
        frames = self.appearance.frames if self.appearance else ()
        self.frame.configure(values=[f"{frame['index']} · {', '.join(map(str, frame['rect']))}" for frame in frames])
        self.frame.set("")
        if frames:
            self.frame.current(0)
        self.select_frame()

    def select_frame(self, _event=None):
        frame = self.frame.current()
        self.masks = []
        if frame >= 0:
            bindings = self.appearance.frames[frame]
            state = self.state.get() if self.state.current() else ""
            self.masks = [mask for key, mask in self.appearance.masks.items()
                          if mask["frame"] == bindings["index"]
                          and (not state or self.index.state(self.appearance, key) == state)]
        self.mask.configure(values=[
            f"{i + 1} · {mask['pixel_count']} px · {self.index.state(self.appearance, mask['id'])}"
            for i, mask in enumerate(self.masks)
        ])
        self.mask.set("")
        if self.masks:
            self.mask.current(0)
        self.preview()

    def preview(self, _event=None):
        self.candidate = None
        self.preview_image.configure(image="")
        self.photos.clear()
        self.save_button.configure(state="disabled")
        self.decision.set("")
        self.note.delete(0, "end")
        self.evidence.set("")
        if self.appearance is None:
            self.status.set("Select a source appearance.")
            return
        frame = self.appearance.frames[self.frame.current()]
        refs = ", ".join(f"{r['member']} #{r['record']}/{r['sprite']}" for r in frame["native_refs"][:5])
        owners = self.appearance.owners[:4]
        remaining = len(self.appearance.owners) - len(owners)
        self.evidence.set(f"{', '.join(owners)}{f' and {remaining} more' if remaining else ''} · {refs}")
        if self.mask.current() < 0:
            self.status.set("No mask candidates for this frame and decision filter.")
            return
        mask = self.masks[self.mask.current()]
        try:
            if self.sheet is None:
                self.sheet = load_sheet(self.appearance.asset, self.source)
            source, region = frame_and_mask(self.sheet, mask)
            padded = ImageOps.expand(region, border=1)
            inside = padded.filter(ImageFilter.MinFilter(3)).crop((1, 1, region.width + 1, region.height + 1))
            edge = ImageChops.subtract(region, inside)
            highlight = Image.new("RGBA", source.size, "#1beab8")
            highlight.putalpha(edge.point(lambda value: value * 3 // 4))
            self.photos.append(ImageTk.PhotoImage(self.display(Image.alpha_composite(source, highlight)), master=self))
            self.preview_image.configure(image=self.photos[0])
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot preview source. {exc}")
            return
        self.candidate = mask["id"]
        state = self.index.state(self.appearance, self.candidate)
        self.status.set(f"{state.replace('_', ' ').capitalize()} · mask {self.candidate[:12]}")
        if state == "pending":
            self.save_button.configure(state="normal")

    def save(self):
        if not self.candidate:
            return
        try:
            path = self.index.save(self.appearance.key, self.candidate, self.decision.get(),
                                   self.reviewer.get(), self.note.get())
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot save review. {exc}")
            return
        self.select_frame()
        self.status.set(f"Saved reference review {path.stem[:22]}…")
