"""Browse, label and review locally extracted semantic component evidence."""
from functools import lru_cache
import json
from pathlib import Path

from ..gui_stub import ImageTk, filedialog, messagebox, tk, ttk
from .component_library import ComponentLibrary, DECISIONS, source_frame
from .inventory import load_source
from .semantic import ANNOTATIONS

LOCAL = Path(__file__).resolve().parents[2] / "local"


class ComponentView(tk.Toplevel):
    PAGE = 80

    def __init__(self, parent, display):
        super().__init__(parent)
        self.title("Character Workshop · Component library")
        self.geometry("985x750")
        self.display = display
        self.library = self.component = None
        self.rows, self.images = [], []
        self.page = 0
        self.source = lru_cache(maxsize=1)(load_source)
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open library…", command=self.open).pack(side="left")
        ttk.Label(bar, text="Search").pack(side="left", padx=(12, 4))
        self.query = tk.StringVar()
        ttk.Entry(bar, textvariable=self.query, width=28).pack(side="left")
        self.query.trace_add("write", self.refresh)
        self.filter = ttk.Combobox(bar, state="readonly", width=16,
                                   values=("pending", "accept", "reject", "needs_changes", "conflict", "all"))
        self.filter.set("pending")
        self.filter.pack(side="left", padx=8)
        self.filter.bind("<<ComboboxSelected>>", self.refresh)
        self.summary = tk.StringVar()
        ttk.Label(bar, textvariable=self.summary).pack(side="left")
        pane = ttk.Frame(self, padding=(8, 0))
        pane.pack(fill="x")
        self.results = ttk.Treeview(pane, columns=("component", "decision", "occurrences"), show="headings",
                                    height=7, selectmode="browse")
        for column, title, size in (("component", "Component", 525), ("decision", "Decision", 130),
                                    ("occurrences", "Occurrences", 100)):
            self.results.column(column, width=size, stretch=column == "component")
            self.results.heading(column, text=title)
        scroll = ttk.Scrollbar(pane, orient="vertical", command=self.results.yview)
        self.results.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.results.pack(fill="x", expand=True)
        self.results.bind("<<TreeviewSelect>>", self.select)
        controls = ttk.Frame(self, padding=8)
        controls.pack(fill="x")
        ttk.Button(controls, text="Previous page", command=lambda: self.show_page(self.page-1)).pack(side="left")
        ttk.Button(controls, text="Next page", command=lambda: self.show_page(self.page+1)).pack(side="left", padx=4)
        ttk.Button(controls, text="Decision history…", command=self.show_history).pack(side="right")
        ttk.Label(controls, text="Source occurrence").pack(side="left", padx=(12, 4))
        self.occurrence = ttk.Combobox(controls, state="readonly", width=47)
        self.occurrence.pack(side="left")
        self.occurrence.bind("<<ComboboxSelected>>", self.preview)
        previews = ttk.Frame(self, padding=8)
        previews.pack(fill="both", expand=True)
        self.panes = []
        for column, title in enumerate(("Source frame", "Mask overlay", "Isolated pixels")):
            panel = ttk.LabelFrame(previews, text=title)
            panel.grid(row=0, column=column, sticky="nsew", padx=3)
            previews.columnconfigure(column, weight=1, uniform="component")
            label = ttk.Label(panel, anchor="center")
            label.pack(fill="both", expand=True)
            self.panes.append(label)
        previews.rowconfigure(0, weight=1)
        form = ttk.Frame(self, padding=8)
        form.pack(fill="x")
        fields = {}
        for column, label in enumerate(("Name", "Role", "Subtype", "Decision", "Reviewer")):
            ttk.Label(form, text=label).grid(row=0, column=column, sticky="w")
            if label in ("Role", "Subtype", "Decision"):
                field = ttk.Combobox(form, state="readonly", width=17)
            else:
                field = ttk.Entry(form, width=22)
            field.grid(row=1, column=column, sticky="ew", padx=(0, 6))
            fields[label] = field
        self.fields = fields
        fields["Role"].configure(values=tuple(ANNOTATIONS))
        fields["Role"].bind("<<ComboboxSelected>>", self.role_changed)
        fields["Decision"].configure(values=DECISIONS)
        ttk.Label(form, text="Rationale").grid(row=2, column=0, sticky="w")
        self.note = ttk.Entry(form)
        self.note.grid(row=3, column=0, columnspan=4, sticky="ew", padx=(0, 6))
        self.supersede = tk.BooleanVar()
        ttk.Checkbutton(form, text="Supersede current decisions", variable=self.supersede).grid(
            row=4, column=0, columnspan=4, sticky="w")
        self.save_button = ttk.Button(form, text="Save decision", state="disabled", command=self.save)
        self.save_button.grid(row=3, column=4, sticky="ew")
        form.columnconfigure(0, weight=1)
        self.status = tk.StringVar(value="Open a local semantic component library.")
        ttk.Label(self, textvariable=self.status, wraplength=950).pack(anchor="w", padx=8, pady=(0, 8))
        default = LOCAL / "character_component_library.json"
        if default.is_file():
            self.read_library(default)

    def open(self):
        name = filedialog.askopenfilename(parent=self, initialdir=LOCAL,
                                         filetypes=[("Component library JSON", "*.json")])
        if name:
            self.read_library(name)

    def read_library(self, path, decisions=None):
        try:
            with Path(path).open(encoding="utf-8") as file:
                report = json.load(file)
            self.library = ComponentLibrary(report, path, decisions or LOCAL / "component_reviews")
            self.source.cache_clear()
            self.refresh()
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.status.set(f"Cannot open component library: {exc}")

    def refresh(self, *_):
        if self.library:
            state = self.filter.get()
            self.rows = list(self.library.search(self.query.get(), status=None if state == "all" else state))
            self.show_page(0)

    def show_page(self, page):
        self.results.delete(*self.results.get_children())
        self.page = min(max(0, page), (max(0, len(self.rows)-1)) // self.PAGE)
        start = self.page*self.PAGE
        end = min(start+self.PAGE, len(self.rows))
        for row, name, status in self.rows[start:end]:
            self.results.insert("", "end", iid=row["id"], values=(name, status, len(row["occurrences"])))
        self.summary.set(f"{start+1:,}–{end:,} of {len(self.rows):,}" if end else "0 components")
        if end:
            self.results.selection_set(self.rows[start][0]["id"])
        self.select()

    def role_changed(self, _event=None):
        kinds = ANNOTATIONS.get(self.fields["Role"].get(), ())
        self.fields["Subtype"].configure(values=kinds)
        self.fields["Subtype"].set(kinds[0] if kinds else "")

    def select(self, _event=None):
        selected = self.results.selection()
        key = selected[0] if selected else None
        if _event is not None and self.component and key == self.component["id"]:
            return
        self.component = self.library.components[key] if key else None
        if not self.component:
            self.occurrence.configure(values=())
            self.occurrence.set("")
            self.preview()
            return
        references = [self.library.references[o["reference"]] for o in self.component["occurrences"]]
        self.occurrence.configure(values=[f"{r['source']['member']} · member {r['member_id']} · job {r['job_id']}"
                                         for r in references])
        self.occurrence.current(0)
        event = self.library.current(key) or {}
        self.previous = tuple(sorted(self.library.heads[key]))
        self.fields["Name"].delete(0, "end")
        self.fields["Name"].insert(0, event.get("name", ""))
        self.fields["Role"].set(event.get("role", self.component["family"]["role"]))
        self.role_changed()
        self.fields["Subtype"].set(event.get("subtype", self.component["subtype"]))
        self.fields["Decision"].set("")
        self.note.delete(0, "end")
        self.supersede.set(False)
        self.preview()

    def preview(self, _event=None):
        self.save_button.configure(state="disabled")
        for pane in self.panes:
            pane.configure(image="")
        self.images = []
        if not self.component:
            self.status.set("No components match this filter.")
            return
        try:
            previews = source_frame(self.component, self.library.references, self.occurrence.current(), self.source)
            for pane, image in zip(self.panes, previews):
                photo = ImageTk.PhotoImage(self.display(image), master=self)
                self.images.append(photo)
                pane.configure(image=photo)
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.status.set(f"Cannot preview component: {exc}")
            return
        evidence = self.component["occurrences"][self.occurrence.current()]
        self.status.set(f"{len(evidence['support'])} corroborating appearances · "
                        f"{len(evidence['contrast'])} comparison appearances · "
                        f"{len(self.previous)} current decisions")
        self.save_button.configure(state="normal")

    def show_history(self):
        if self.component:
            history = self.library.history[self.component["id"]]
            body = "\n\n".join(f"{e['decision']} · {e['reviewer']} · {key[:12]}\n{e['note']}"
                               for key, e in history.items())
            messagebox.showinfo("Decision history", body or "No decisions recorded.", parent=self)

    def save(self):
        if self.component:
            key = self.component["id"]
            if self.previous and not self.supersede.get():
                self.status.set("Select Supersede current decisions to revise or undo an existing decision.")
                return
            try:
                self.library.save(key, self.fields["Decision"].get(), name=self.fields["Name"].get(),
                                  role=self.fields["Role"].get(), subtype=self.fields["Subtype"].get(),
                                  reviewer=self.fields["Reviewer"].get(), note=self.note.get(), previous=self.previous)
                self.refresh()
                self.status.set(f"Saved component decision · {key[:12]}")
            except (ValueError, KeyError, OSError) as exc:
                self.status.set(f"Cannot save component decision: {exc}")
