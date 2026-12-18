"""Local-only review of existing external field character sheets."""
import json

from PIL import Image

from ..gui_stub import tk, ttk, ImageTk, messagebox
from . import remaster as R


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
        self.query = tk.StringVar(self)
        self.reviewer = tk.StringVar(self)
        self.reason = tk.StringVar(self)
        bar = ttk.Frame(self, padding=6)
        bar.pack(fill="x")
        ttk.Label(bar, text="Search by sheet, note or comparison").pack(side="left")
        ttk.Entry(bar, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=6)
        self.filter = ttk.Combobox(bar, state="readonly",
                                   values=("Declared", "All", "Pending", "Needs review", "Needs changes",
                                           "Prior conversions", "Missing slot", "Unlocked donors"))
        self.filter.current(0)
        self.filter.pack(side="left")
        self.filter.bind("<<ComboboxSelected>>", self.refresh)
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
        self.images = [ttk.Label(body, anchor="center", compound="top") for _ in range(2)]
        for label in self.images:
            label.pack(side="left", expand=True, fill="both")
        self.refresh()

    def refresh(self, *_, index=0):
        self.queue.delete(0, "end")
        self.rows = []
        mode = self.filter.get()
        for row in self.report["rows"]:
            if mode == "Declared" and row["declared"] == "unlisted":
                continue
            if mode == "Missing slot" and not row["missing_bindings"]:
                continue
            if mode == "Unlocked donors" and (row["protected"] or not row["android_size"] or not row["donors"]):
                continue
            if self.query.get().casefold() not in " ".join(row[k] for k in ("path", "target", "note", "comparison")).casefold():
                continue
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
            if mode == "Prior conversions" and state not in ("approved match", "previously confirmed", "conversion covered"):
                continue
            self.rows.append((row, state, evidence))
            self.queue.insert("end", f"{row['path']}  {state}")
        if self.rows:
            index = min(index, len(self.rows) - 1)
            self.queue.selection_set(index)
            self.queue.see(index)
        self.select()

    def select(self, *_):
        self.row = None
        self.reason.set("")
        self.info.configure(text="No matching sheets")
        for label in self.images:
            label.configure(image="", text="")
        for button in [*self.buttons, self.link]:
            button.configure(state="disabled")
        if not self.queue.curselection():
            return
        row, state, evidence = self.rows[self.queue.curselection()[0]]
        try:
            pair = R.inspect_pair(self.report, row)
        except (ValueError, OSError) as exc:
            self.info.configure(text=str(exc))
            return
        for label, image, title in zip(self.images, pair, ("External", "Android target hint")):
            if image is None:
                label.configure(text=title + " unavailable")
                continue
            w, h = image.size
            scale = min(300 / w, 400 / h)
            preview = image.resize((max(1, int(w*scale)), max(1, int(h*scale))), Image.Resampling.NEAREST)
            label.photo = ImageTk.PhotoImage(preview, master=self)
            label.configure(image=label.photo, text=f"{title} · {w} × {h}")
        self.row = row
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
        if state == "accept-reference" and not row["protected"] and len(self.bindings) == 1:
            self.link.configure(state="normal")

    def save(self, decision):
        try:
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
