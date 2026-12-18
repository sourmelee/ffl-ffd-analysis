"""Local-only review of existing external field character sheets."""
import json

from PIL import Image

from ..gui_stub import tk, ttk, ImageTk, messagebox
from . import remaster as R
from . import variant_review


def open_review(parent):
    try:
        report = json.loads(R.REPORT.read_text(encoding="utf-8"))
        if report.get("schema") != R.SCHEMA:
            raise ValueError("Unsupported report")
        Review(parent, report)
    except (OSError, ValueError) as exc:
        messagebox.showerror("External sheets", f"{exc}\nRun python tools/recreation.py remaster first.", parent=parent)


class Review(tk.Toplevel):
    def __init__(self, parent, report):
        super().__init__(parent)
        self.title("External character references · local review only")
        self.geometry("1060x740")
        self.report = report
        self.conversions = R.prior_conversions()
        self.row = None
        self.pair = (None, None)
        self.query = tk.StringVar(self)
        self.reviewer = tk.StringVar(self)
        self.reason = tk.StringVar(self)
        bar = ttk.Frame(self, padding=6)
        bar.pack(fill="x")
        ttk.Label(bar, text="Search by sheet, note or comparison").pack(side="left")
        ttk.Entry(bar, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=6)
        self.filter = ttk.Combobox(bar, state="readonly",
                                   values=("Declared", "All", "Pending", "Needs review", "Needs changes",
                                           "Prior conversions", "Missing slot", "Recovered targets", "Unlocked donors"))
        self.filter.current(0)
        self.filter.pack(side="left")
        self.filter.bind("<<ComboboxSelected>>", self.refresh)
        ttk.Label(bar, text="Zoom").pack(side="left", padx=(8, 3))
        self.zoom = ttk.Combobox(bar, state="readonly", width=4,
                                 values=tuple(f"{n}×" for n in range(1, 9)))
        self.zoom.current(0)
        self.zoom.pack(side="left")
        self.zoom.bind("<<ComboboxSelected>>", self.render_previews)
        self.query.trace_add("write", self.refresh)
        actions = ttk.Frame(self, padding=6)
        actions.pack(side="bottom", fill="x")
        for label, var in (("Reviewer", self.reviewer), ("Reason", self.reason)):
            ttk.Label(actions, text=label).pack(side="left")
            ttk.Entry(actions, textvariable=var, width=15).pack(side="left", padx=4, fill="x", expand=label == "Reason")
        self.buttons = []
        for decision in R.DECISIONS:
            button = ttk.Button(actions, text=decision.replace("-", " ").capitalize(),
                                command=lambda d=decision: self.save(d))
            button.pack(side="left")
            self.buttons.append(button)
        self.link = ttk.Button(actions, text="Link to FFTrainman…", command=self.export)
        self.link.pack(side="right")
        body = ttk.Frame(self, padding=6)
        body.pack(fill="both", expand=True)
        self.queue = tk.Listbox(body, width=40, exportselection=False)
        self.queue.pack(side="left", fill="y")
        scroll = ttk.Scrollbar(body, command=self.queue.yview)
        scroll.pack(side="left", fill="y")
        self.queue.configure(yscrollcommand=scroll.set)
        self.queue.bind("<<ListboxSelect>>", self.select)
        self.info = ttk.Label(body, wraplength=635, justify="left", padding=8)
        self.info.pack(fill="x")
        self.variant_button = ttk.Button(body, text="Review palette and pose order…",
                                         command=self.open_variant_review)
        self.variation = ttk.Combobox(body, state="readonly")
        self.variation.bind("<<ComboboxSelected>>", self.select_variation)
        previews = ttk.Frame(body)
        previews.pack(fill="both", expand=True)
        previews.rowconfigure(0, weight=1)
        self.images = []
        for column, title in enumerate(("External", "Android target hint")):
            previews.columnconfigure(column, weight=1, uniform="preview")
            panel = ttk.LabelFrame(previews, text=title)
            panel.grid(row=0, column=column, sticky="nsew", padx=3)
            panel.rowconfigure(0, weight=1)
            panel.columnconfigure(0, weight=1)
            canvas = tk.Canvas(panel, width=1, height=1, highlightthickness=0)
            horizontal = ttk.Scrollbar(panel, orient="horizontal", command=canvas.xview)
            vertical = ttk.Scrollbar(panel, orient="vertical", command=canvas.yview)
            canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
            canvas.grid(row=0, column=0, sticky="nsew")
            horizontal.grid(row=1, column=0, sticky="ew")
            vertical.grid(row=0, column=1, sticky="ns")
            self.images.append(canvas)
        self.refresh()

    def render_previews(self, *_):
        scale = self.zoom.current() + 1
        for canvas, image in zip(self.images, self.pair):
            canvas.delete("all")
            canvas.photo = None
            width, height = 0, 0
            if image is not None:
                width, height = image.width * scale, image.height * scale
                preview = image.resize((width, height), Image.Resampling.NEAREST)
                canvas.photo = ImageTk.PhotoImage(preview, master=self)
                canvas.create_image(0, 0, image=canvas.photo, anchor="nw")
            canvas.configure(scrollregion=(0, 0, width, height))
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)

    def refresh(self, *_, index=0):
        self.queue.delete(0, "end")
        self.rows = []
        mode = self.filter.get()
        self.groups = {}
        reviewed_copies = {}
        for group in R.recovered_target_groups(self.report, self.conversions):
            try:
                event = R.saved_review(group, R.LOCAL / "targets")
                state = event["decision"] if event else "pending"
                evidence = f"{event['reviewer']} · {event['reason']}" if event else ""
            except (OSError, ValueError):
                state, evidence = "invalid", "Saved target review could not be read"
            if state != "pending":
                for member in group["rows"]:
                    reviewed_copies[member["revision"]] = (state, "Target review · " + evidence)
            if mode == "Recovered targets":
                if self.query.get().strip().casefold() not in group["target"]:
                    continue
                row = group["variants"][0]
                self.groups[group["target"]] = group
                self.rows.append((row, state, evidence))
                self.queue.insert("end", f"{group['target']}  {state}")
        for row in (() if mode == "Recovered targets" else self.report["rows"]):
            if mode == "Declared" and row["declared"] == "unlisted":
                continue
            if mode == "Missing slot" and not row["missing_bindings"]:
                continue
            if mode == "Unlocked donors" and (row["protected"] or not row["android_size"] or not row["donors"]):
                continue
            if self.query.get().casefold() not in " ".join(row[k] for k in ("path", "target", "note", "comparison")).casefold():
                continue
            if row["revision"] in reviewed_copies:
                decision, evidence = reviewed_copies[row["revision"]]
                state = f"target {decision}"
            else:
                try:
                    state, evidence = R.queue_review(row, self.conversions)
                except (OSError, ValueError):
                    state, evidence = "invalid", "Saved review could not be read"
            if mode == "Pending" and state != "pending":
                continue
            if mode == "Needs review" and not R.needs_review(row, state):
                continue
            if mode == "Needs changes" and state != "needs-changes":
                continue
            if mode == "Prior conversions" and state not in (
                    "approved match", "previously confirmed", "conversion covered", "approved source"):
                continue
            self.rows.append((row, state, evidence))
            self.queue.insert("end", f"{row['path']}  {state}")
        if self.rows:
            index = min(index, len(self.rows) - 1)
            self.queue.selection_set(index)
            self.queue.see(index)
        self.select()

    def select_variation(self, *_):
        self.select(variant=self.variation.current())

    def select(self, *_, variant=0):
        self.row = None
        self.reason.set("")
        self.info.configure(text="No matching sheets")
        self.variant_button.pack_forget()
        self.variation.pack_forget()
        self.pair = (None, None)
        self.render_previews()
        for button in [*self.buttons, self.link]:
            button.configure(state="disabled")
        if not self.queue.curselection():
            return
        row, state, evidence = self.rows[self.queue.curselection()[0]]
        group = self.groups.get(row["target"])
        if group:
            row = group["variants"][variant]
            evidence = f"{len(group['rows'])} copies · {len(group['variants'])} distinct previews · one target decision\n{evidence}"
            if len(group["variants"]) > 1:
                self.variation.configure(values=[a["path"] for a in group["variants"]])
                self.variation.current(variant)
                self.variation.pack(fill="x", after=self.info)
        try:
            pair = R.inspect_pair(self.report, row)
        except (ValueError, OSError) as exc:
            self.info.configure(text=str(exc))
            return
        self.pair = pair
        self.render_previews()
        self.row = row
        if row["target"] == variant_review.TARGET and row["path"] == variant_review.REFERENCE_PATH:
            self.variant_button.pack(anchor="w", after=self.info, padx=8, pady=(0, 4))
        donors = [f"{d['slot']} #{d['entry']} p{d['palette']}" for d in row["donors"]]
        checks = [f"{c['hits']}/{c['visible']} visible regions matched, "
                  f"{sum(p['comparison'] == 'same silhouette only' for p in c['parts'])} silhouette only"
                  for c in row["region_checks"]]
        shapes = sorted({entry for c in row["region_checks"] for p in c["parts"]
                         for entry in p["silhouette_only_entries"]})
        if shapes:
            checks.append("shape-only entries " + ", ".join(map(str, shapes)))
        self.bindings = [b for b in row["missing_bindings"] if b["fits"]]
        missing = [f"{b['slot']} record {b['record']} ({', '.join(b['owners'])}), "
                   f"{b['rectangles']} rectangles, fits={b['fits']}" for b in row["missing_bindings"]]
        self.info.configure(text="\n".join([
            f"{row['target']} · {row['declared']} · {state} · {row['comparison']}",
            " · ".join(f"{title} {image.width} × {image.height}" if image else f"{title} unavailable"
                       for title, image in zip(("External", "Android"), pair)),
            evidence,
            row["note"] or "No provenance declaration",
            "Protected by " + (", ".join(row["protected"]) or "no enabled recipe"),
            "Existing drafts · " + (", ".join(row["alternatives"]) or "none"),
            f"Mobile donor hits ({len(donors)}) · " + (", ".join(donors[:3]) or "none"),
            "Donor record 1 comparison · " + (", ".join(checks) or "not tested"),
            "Missing field bindings · " + (" / ".join(missing) or "none"),
            "Check identity independently. Acceptance never promotes a conversion."]))
        if state in ("pending", "conversion covered"):
            for button in self.buttons:
                button.configure(state="normal")
        if not group and state == "accept-reference" and not row["protected"] and len(self.bindings) == 1:
            self.link.configure(state="normal")

    def open_variant_review(self):
        variant_review.open_variant_review(self, self.report, self.row)

    def save(self, decision):
        try:
            group = self.groups.get(self.row["target"])
            if group:
                R.decide_recovered_target(self.report, group, decision, self.reviewer.get(), self.reason.get())
            else:
                R.decide(self.report, self.row, decision, self.reviewer.get(), self.reason.get())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Review", str(exc), parent=self)
            return
        self.refresh(index=self.queue.curselection()[0])

    def export(self):
        binding = self.bindings[0]
        if not messagebox.askyesno("Confirm identity", f"Use {self.row['path']} for {binding['slot']} "
                                    f"record {binding['record']} ({', '.join(binding['owners'])})?\n"
                                    "Matching dimensions do not establish identity.", parent=self):
            return
        try:
            link = R.trainman_link(self.report, self.row, binding)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Link", str(exc), parent=self)
            return
        messagebox.showinfo("Local reference", str(link), parent=self)
