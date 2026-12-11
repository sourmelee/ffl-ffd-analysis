"""Visual alignment and human review of comparable party poses."""
from functools import lru_cache
import json
from pathlib import Path

from ..gui_stub import ImageTk, filedialog, tk, ttk
from .core import identity
from .inventory import load_source
from .mask_review import write_review
from .party_poses import (DEFAULT_REVIEWS, DEFAULT_STUDY, POSE_SCHEMA, apply_reviews,
                          load_comparison, make_review, read_pose_reviews, review_index)
from .pose_alignment import MAX_OFFSET


def pair_label(pair):
    chapter = Path(pair["source"]).name
    job = f" · job {pair['job']} {pair['job_name']}" if pair["context"] == "job" else ""
    return (f"{chapter} · {pair['name']} ({pair['member_id']}) · chpk {pair['entry']} p{pair['palette']} "
            f"· {pair['context']}{job}")


class PoseView(tk.Toplevel):
    def __init__(self, parent, display):
        super().__init__(parent)
        self.title("Character Workshop · Party pose alignment")
        self.geometry("1060x755")
        self.display = display
        self.report = self.pair = self.row = self.comparison = None
        self.pairs = []
        self.images = []
        self.review_dir = DEFAULT_REVIEWS
        self.source = lru_cache(maxsize=2)(load_source)
        self.status = tk.StringVar(value="Open a party pose coverage report.")
        self.metrics = tk.StringVar()
        controls = ttk.Frame(self, padding=8)
        controls.pack(fill="x")
        ttk.Button(controls, text="Open pose report…", command=self.open).pack(side="left")
        ttk.Button(controls, text="Review folder…", command=self.choose_reviews).pack(side="left", padx=4)
        ttk.Button(controls, text="Reload decisions", command=self.reload_reviews).pack(side="left")
        ttk.Label(controls, text="Filter looks").pack(side="left", padx=(12, 4))
        self.query = tk.StringVar()
        ttk.Entry(controls, textvariable=self.query, width=26).pack(side="left")
        self.query.trace_add("write", self.refresh_pairs)
        self.look = ttk.Combobox(self, state="readonly")
        self.look.pack(fill="x", padx=8)
        self.look.bind("<<ComboboxSelected>>", self.select_pair)
        table = ttk.Frame(self, padding=8)
        table.pack(fill="x")
        self.keys = ttk.Treeview(table, columns=("animation", "key", "coverage", "exact", "review"),
                                 show="headings", selectmode="browse", height=7)
        for column, title, size in (("animation", "Animation", 88), ("key", "Key", 56),
                                    ("coverage", "Ranked overlap / Mobile visible", 235),
                                    ("exact", "Exact RGBA", 112), ("review", "Decision or gap", 230)):
            self.keys.heading(column, text=title)
            self.keys.column(column, width=size, stretch=column == "review")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.keys.yview)
        self.keys.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.keys.pack(side="left", fill="x", expand=True)
        self.keys.bind("<<TreeviewSelect>>", self.select_pose)

        offsets = ttk.Frame(self, padding=(8, 0))
        offsets.pack(fill="x")
        self.dx, self.dy = tk.StringVar(value="0"), tk.StringVar(value="0")
        for label, variable in (("Android X", self.dx), ("Android Y", self.dy)):
            ttk.Label(offsets, text=label).pack(side="left", padx=(0, 4))
            spin = ttk.Spinbox(offsets, from_=-MAX_OFFSET, to=MAX_OFFSET, width=5, textvariable=variable)
            spin.pack(side="left", padx=(0, 10))
            variable.trace_add("write", self.offset_changed)
        self.ranked = ttk.Combobox(offsets, state="readonly", width=25)
        self.ranked.pack(side="left")
        self.ranked.bind("<<ComboboxSelected>>", self.use_ranked)
        ttk.Button(offsets, text="Native origin", command=lambda: self.set_offset(0, 0)).pack(side="left", padx=4)
        ttk.Button(offsets, text="Next pending key", command=self.next_pending).pack(side="left", padx=4)
        ttk.Label(self, textvariable=self.metrics).pack(anchor="w", padx=8, pady=(4, 0))

        strip = ttk.Frame(self, padding=8)
        strip.pack(fill="both", expand=True)
        self.panes = []
        for column, title in enumerate(("Mobile ×2", "Android aligned", "Overlay", "Pixel differences")):
            frame = ttk.LabelFrame(strip, text=title, padding=4)
            frame.grid(row=0, column=column, sticky="nsew", padx=3)
            strip.columnconfigure(column, weight=1, uniform="pose")
            panel = ttk.Label(frame, anchor="center")
            panel.pack(fill="both", expand=True)
            self.panes.append(panel)
        strip.rowconfigure(0, weight=1)
        ttk.Label(self, text="Pink · Mobile only    Blue · Android only    Gold · overlaps, RGBA differs    Green · exact RGBA").pack(
            anchor="w", padx=8)
        review = ttk.Frame(self, padding=8)
        review.pack(fill="x")
        for column, label in enumerate(("Reviewer", "Decision", "Rationale")):
            ttk.Label(review, text=label).grid(row=0, column=column, sticky="w")
        self.reviewer = ttk.Entry(review, width=19)
        self.decision = ttk.Combobox(review, state="readonly", width=16,
                                    values=("accept", "reject", "needs_changes"))
        self.note = ttk.Entry(review)
        for i, field in enumerate((self.reviewer, self.decision, self.note)):
            field.grid(row=1, column=i, sticky="ew", padx=(0, 8))
        review.columnconfigure(2, weight=1)
        self.save_button = ttk.Button(review, text="Save pose decision", state="disabled", command=self.save)
        self.save_button.grid(row=1, column=3)
        ttk.Label(self, textvariable=self.status, wraplength=1020).pack(anchor="w", padx=8, pady=(0, 8))
        if DEFAULT_STUDY.is_file():
            self.read_report(DEFAULT_STUDY)

    def open(self):
        name = filedialog.askopenfilename(parent=self, initialdir=DEFAULT_STUDY.parent,
                                         filetypes=[("Pose coverage JSON", "*.json")])
        if name:
            self.read_report(name)

    def read_report(self, path, review_dir=None):
        try:
            with Path(path).open(encoding="utf-8") as file:
                report = json.load(file)
            if report.get("schema") != POSE_SCHEMA:
                raise ValueError("Choose a Character Workshop party pose coverage report")
            self.path, self.report = Path(path), report
            if review_dir:
                self.review_dir = Path(review_dir)
            self.source.cache_clear()
            self.reload_reviews()
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.status.set(f"Cannot open pose report: {exc}")

    def choose_reviews(self):
        path = filedialog.askdirectory(parent=self, mustexist=True)
        if path:
            self.review_dir = Path(path).resolve()
            self.reload_reviews()

    def reload_reviews(self):
        if self.report:
            events, errors = read_pose_reviews(self.review_dir)
            self.review_events = review_index(events)
            self.review_errors = len(errors)
            self.refresh_pairs()

    def refresh_pairs(self, *_):
        if not self.report:
            return
        term = self.query.get().strip().casefold()
        self.pairs = [(pair_label(pair), pair) for pair in self.report["pairs"]
                      if term in pair_label(pair).casefold()]
        self.look.configure(values=[label for label, _ in self.pairs])
        self.look.set("")
        if self.pairs:
            self.look.current(0)
        self.select_pair()

    def select_pair(self, _event=None):
        self.keys.delete(*self.keys.get_children())
        index = self.look.current()
        self.pair = self.pairs[index][1] if index >= 0 else None
        self.by_id = {}
        first = None
        for row in self.pair["poses"] if self.pair else ():
            self.by_id[row["id"]] = row
            if row["status"] == "comparable":
                apply_reviews(row, None, self.review_events.get(row["id"], ()))
                if first is None:
                    first = row["id"]
            self.show_row(row)
        if first:
            self.keys.selection_set(first)
            self.keys.see(first)
        self.select_pose()

    def show_row(self, row):
        top = row["ranked"][0] if row["status"] == "comparable" else None
        values = (row["animation"], row["key"], "" if top is None else f"{top['overlap']} / {top['mobile_visible']}",
                  "" if top is None else top["exact_rgba"], row.get("review", row["status"]).replace("_", " "))
        if self.keys.exists(row["id"]):
            self.keys.item(row["id"], values=values)
        else:
            self.keys.insert("", "end", iid=row["id"], values=values)

    def select_pose(self, _event=None):
        selected = self.keys.selection()
        row = self.by_id[selected[0]] if selected else None
        if _event is not None and row is self.row:
            return
        self.row, self.comparison = row, None
        self.ranked.configure(values=())
        self.ranked.set("")
        self.decision.set("")
        self.note.delete(0, "end")
        self.images = []
        self.metrics.set("")
        for pane in self.panes:
            pane.configure(image="")
        self.save_button.configure(state="disabled")
        if not row:
            gaps = len(self.report["gaps"])
            self.status.set(f"No comparable selection. The report lists {gaps:,} look gaps.")
            return
        if row["status"] != "comparable":
            self.status.set(f"Pose gap · {row['status'].replace('_', ' ')}")
            return
        try:
            self.comparison = load_comparison(self.pair, row, self.source)
            self.ranked.configure(values=[f"#{i}  X {option['dx']:+d}  Y {option['dy']:+d}  ·  {option['overlap']} px"
                                          for i, option in enumerate(row["ranked"], 1)])
            self.ranked.current(0)
            if offset := row.get("reviewed_offset"):
                self.set_offset(*offset)
            else:
                self.use_ranked()
            self.status.set(f"{row['review'].capitalize()} · {row['id'][:12]} · {self.review_dir}" +
                            (f" · {self.review_errors} unreadable review files" if self.review_errors else ""))
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.status.set(f"Cannot show pose: {exc}")

    def set_offset(self, dx, dy):
        self.dx.set(str(dx))
        self.dy.set(str(dy))

    def use_ranked(self, _event=None):
        if self.comparison:
            option = self.row["ranked"][max(0, self.ranked.current())]
            self.set_offset(option["dx"], option["dy"])

    def next_pending(self):
        children = list(self.keys.get_children())
        selection = self.keys.selection()
        start = children.index(selection[0])+1 if selection else 0
        for key in children[start:] + children[:start]:
            if self.by_id[key].get("review") == "pending":
                self.keys.selection_set(key)
                self.keys.see(key)
                return
        self.status.set("No pending comparable keys in this look.")

    def offset_changed(self, *_):
        if not self.comparison:
            return
        try:
            dx, dy = int(self.dx.get()), int(self.dy.get())
            score = self.comparison.score(dx, dy)
        except ValueError:
            self.metrics.set(f"Use integer offsets from {-MAX_OFFSET} to {MAX_OFFSET}.")
            self.save_button.configure(state="disabled")
            return
        try:
            self.images = [ImageTk.PhotoImage(self.display(frame), master=self)
                           for frame in self.comparison.previews(dx, dy)]
        except ValueError as exc:
            self.metrics.set(str(exc))
            self.save_button.configure(state="disabled")
            return
        for pane, photo in zip(self.panes, self.images):
            pane.configure(image=photo)
        self.metrics.set(f"Overlap {score['overlap']:,} / {score['mobile_visible']:,} Mobile pixels · "
                         f"{score['exact_rgba']:,} exact RGBA · {score['mobile_uncovered']:,} Mobile only · "
                         f"{score['android_extra']:,} Android only")
        self.save_button.configure(state="normal" if self.row["review"] == "pending" else "disabled")

    def save(self):
        if not self.comparison:
            return
        try:
            events, _ = read_pose_reviews(self.review_dir)
            previous = review_index(events).get(self.row["id"], ())
            apply_reviews(self.row, self.comparison, previous)
            if self.row["review"] != "pending":
                self.show_row(self.row)
                self.save_button.configure(state="disabled")
                raise ValueError("This pose already has a current decision")
            dx, dy = int(self.dx.get()), int(self.dy.get())
            current = load_comparison(self.pair, self.row)
            event = make_review(self.row, current, dx, dy, self.decision.get(),
                                self.reviewer.get(), self.note.get())
            path = self.review_dir / f"pose-{identity(event)}.json"
            write_review(path, self.path, self.report, event, create_parent=self.review_dir == DEFAULT_REVIEWS)
            self.review_events[self.row["id"]].append(event)
            apply_reviews(self.row, current, [event])
            self.show_row(self.row)
            self.save_button.configure(state="disabled")
            self.status.set("Saved pose decision. Rerank to include it in the coverage report.")
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.status.set(f"Cannot save pose decision: {exc}")
