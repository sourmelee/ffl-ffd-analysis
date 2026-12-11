"""Layered pixel editor for custom blank body projects."""
from pathlib import Path
from zipfile import BadZipFile

from PIL import Image, ImageColor, ImageDraw

from ..gui_stub import ImageTk, filedialog, messagebox, tk, ttk
from .body_project import (CELL, DEFAULT_TEMPLATES, EDITABLE, KINDS, LAYERS, PROJECTS, BodyProject,
                           load_project, load_templates, read_artwork, save_project)

EDITOR_SCALE = 12
SHEET_SCALE = 2
FILE_ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError,
               BadZipFile, Image.DecompressionBombError)


def _label(pose, index):
    facing = {"down": "Front", "up": "Back", "left": "Left", "right": "Right"}.get(pose.facing, pose.facing)
    return f"{index+1:02d} · {facing} · {pose.motion.replace('_', ' ').capitalize()}"


def checker(image, scale, check):
    image = image.resize((image.width*scale, image.height*scale), Image.Resampling.NEAREST)
    back = Image.new("RGBA", image.size, "#dce4ef")
    draw = ImageDraw.Draw(back)
    for y in range(0, image.height, check):
        for x in range(0, image.width, check):
            if (x//check + y//check) % 2:
                draw.rectangle((x, y, x+check-1, y+check-1), fill="#a9bace")
    return Image.alpha_composite(back, image)


def cycle_indices(kind, sheet, index):
    if kind == "field":
        facing = sheet.poses[index].facing
        walk = {pose.motion: i for i, pose in enumerate(sheet.poses) if pose.facing == facing
                and pose.motion in ("idle", "step_a", "step_b")}
        if all(motion in walk for motion in ("idle", "step_a", "step_b")):
            return [walk[key] for key in ("idle", "step_a", "idle", "step_b")]
    return list(range(len(sheet.poses)))


class BodyEditor(tk.Toplevel):
    def __init__(self, parent, *, default_pack=DEFAULT_TEMPLATES, project_dir=PROJECTS):
        super().__init__(parent)
        self.title("Character Workshop · Custom bodies")
        self.geometry("1040x665")
        self.minsize(910, 590)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.project_dir = Path(project_dir)
        self.project = self.project_path = self.project_hash = None
        self.templates = {}
        self.kind, self.pose = "field", 0
        self.photos = {}
        self.play_job = None
        self.last = self.stamp = None
        self.color = "#4965b4"
        self.status = tk.StringVar(value="Open a blank body pack to begin.")
        self.location = tk.StringVar()
        self._build()
        pack = Path(default_pack)
        if not pack.exists() and pack.with_suffix(".zip").is_file():
            pack = pack.with_suffix(".zip")
        if pack.exists():
            self.import_templates(pack)

    def _build(self):
        ttk.Label(self, text="Custom bodies", font=("TkDefaultFont", 16, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        toolbar = ttk.Frame(self, padding=(12, 4))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Import body pack…", command=self.choose_pack).pack(side="left")
        ttk.Button(toolbar, text="Open project…", command=self.open_project).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Save project", command=self.save).pack(side="left")
        ttk.Button(toolbar, text="Save as…", command=lambda: self.save(as_new=True)).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Export sheet PNG…", command=self.export).pack(side="left")

        selectors = ttk.Frame(self, padding=(12, 4))
        selectors.pack(fill="x")
        ttk.Label(selectors, text="Body").pack(side="left")
        self.body_picker = ttk.Combobox(selectors, state="readonly", width=13)
        self.body_picker.pack(side="left", padx=4)
        self.body_picker.bind("<<ComboboxSelected>>", self.change_body)
        ttk.Button(selectors, text="New", command=lambda: self.change_body(reset=True)).pack(side="left", padx=(0, 10))
        self.context = ttk.Combobox(selectors, state="readonly", values=("Field", "Battle"), width=9)
        self.context.set("Field")
        self.context.pack(side="left", padx=4)
        self.context.bind("<<ComboboxSelected>>", self.change_context)
        self.pose_picker = ttk.Combobox(selectors, state="readonly", width=32)
        self.pose_picker.pack(side="left", padx=4)
        self.pose_picker.bind("<<ComboboxSelected>>", self.pick_pose)
        self.play_button = ttk.Button(selectors, text="Play poses", command=self.toggle_play)
        self.play_button.pack(side="left", padx=4)

        body = ttk.Frame(self, padding=(12, 8))
        body.pack(fill="both", expand=True)
        layers = ttk.LabelFrame(body, text="Artwork layers", padding=8)
        layers.pack(side="left", fill="y")
        self.layer = tk.StringVar(value="Front hair")
        self.visibility = {}
        for index, name in enumerate(reversed(LAYERS)):
            if name == "Body":
                ttk.Label(layers, text="Body · base").grid(row=index, column=1, sticky="w")
                continue
            flag = tk.BooleanVar(value=True)
            self.visibility[name] = flag
            ttk.Checkbutton(layers, variable=flag, command=lambda key=name: self.toggle_layer(key)).grid(
                row=index, column=0, sticky="w")
            ttk.Radiobutton(layers, text=name, value=name, variable=self.layer).grid(row=index, column=1, sticky="w")
        actions = ttk.Frame(layers)
        actions.grid(row=len(LAYERS), columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="Import layer sheet…", command=self.import_sheet).pack(fill="x", pady=2)
        ttk.Button(actions, text="Place PNG on pose…", command=self.choose_stamp).pack(fill="x", pady=2)
        ttk.Button(actions, text="Clear pose layer", command=self.clear_pose).pack(fill="x", pady=2)
        ttk.Button(actions, text="Undo edit", command=self.undo).pack(fill="x", pady=2)

        center = ttk.LabelFrame(body, text="Pose editor", padding=8)
        center.pack(side="left", fill="y", padx=10)
        self.canvas = tk.Canvas(center, width=CELL[0]*EDITOR_SCALE, height=CELL[1]*EDITOR_SCALE,
                                highlightthickness=0, background="#dce4ef")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        tools = ttk.Frame(center)
        tools.pack(fill="x", pady=6)
        self.tool = tk.StringVar(value="brush")
        for label, value in (("Brush", "brush"), ("Eraser", "eraser")):
            ttk.Radiobutton(tools, text=label, variable=self.tool, value=value,
                            command=self.cancel_stamp).pack(side="left")
        ttk.Button(center, text="Brush color…", command=self.choose_color).pack(anchor="w")
        self.swatch = tk.Label(center, text=self.color, background=self.color, foreground="#ffffff", width=10)
        self.swatch.pack(anchor="w", pady=4)
        self.guides = tk.BooleanVar(value=True)
        ttk.Checkbutton(center, text="Grid and attachment points", variable=self.guides,
                        command=self.refresh_canvas).pack(anchor="w")

        previews = ttk.LabelFrame(body, text="Pose sheets · click a cell to edit", padding=8)
        previews.pack(side="left", fill="both", expand=True)
        self.atlases = {}
        for col, (kind, (cols, rows)) in enumerate(KINDS.items()):
            ttk.Label(previews, text=kind.capitalize()).grid(row=0, column=col, sticky="w")
            atlas = tk.Canvas(previews, width=cols*CELL[0]*SHEET_SCALE, height=rows*CELL[1]*SHEET_SCALE,
                              highlightthickness=0, background="#dce4ef")
            atlas.grid(row=1, column=col, sticky="nw", padx=(0, 10))
            atlas.bind("<Button-1>", lambda event, key=kind: self.select_cell(key, event.x, event.y))
            self.atlases[kind] = atlas
        ttk.Label(previews, textvariable=self.location, wraplength=410).grid(row=2, columnspan=2, sticky="w", pady=5)
        ttk.Label(self, textvariable=self.status, wraplength=1000).pack(anchor="w", padx=12, pady=(2, 8))

    def choose_pack(self):
        path = filedialog.askopenfilename(parent=self, initialdir=DEFAULT_TEMPLATES.parent,
                                         filetypes=[("Blank body pack", ("*.zip", "*.json"))])
        if path:
            self.import_templates(path)

    def import_templates(self, path):
        try:
            templates = load_templates(path)
            if not self.can_replace():
                return False
            self.templates = templates
            name, sheets = next(iter(templates.items()))
            self.take_project(BodyProject(name, sheets))
            self.status.set(f"Imported {len(templates)} custom body types.")
            return True
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot import body pack: {exc}")
            return False

    def can_replace(self):
        if not self.project or not self.project.dirty:
            return True
        decision = messagebox.askyesnocancel("Unsaved artwork", "Save changes to this custom body project?",
                                             parent=self)
        return (decision is True and self.save()) or decision is False

    def take_project(self, project, path=None, previous_hash=None):
        self.stop_play()
        self.last = self.stamp = None
        self.project, self.project_path, self.project_hash = project, path, previous_hash
        self.body_picker.configure(values=tuple(name.title() for name in self.body_options()))
        self.body_picker.set(project.body_type.title())
        self.kind, self.pose = "field", 0
        self.context.set("Field")
        for key, flag in self.visibility.items():
            flag.set(key in project.visible)
        self.pick_kind()

    def body_options(self):
        result = dict(self.templates)
        if self.project:
            result.setdefault(self.project.body_type, self.project.sheets)
        return result

    def change_body(self, _event=None, *, reset=False):
        i = self.body_picker.current()
        if i < 0:
            return
        name, sheets = list(self.body_options().items())[i]
        if not reset and self.project and name == self.project.body_type:
            return
        if self.can_replace():
            if reset and self.project and name == self.project.body_type:
                sheets = self.project.sheets
            self.take_project(BodyProject(name, sheets))
            self.status.set(f"New {name.title()} project.")
        elif self.project:
            self.body_picker.set(self.project.body_type.title())

    def change_context(self, _event=None):
        self.stop_play()
        self.kind, self.pose = self.context.get().lower(), 0
        self.pick_kind()

    def pick_kind(self):
        if self.project:
            self.pose_picker.configure(values=tuple(_label(pose, i)
                for i, pose in enumerate(self.project.sheets[self.kind].poses)))
            self.pose_picker.current(self.pose)
            self.refresh()

    def pick_pose(self, _event=None):
        if self.project and self.pose_picker.current() >= 0:
            self.stop_play()
            self.pose = self.pose_picker.current()
            self.refresh()

    def select_cell(self, kind, x, y):
        if self.project:
            cols, rows = KINDS[kind]
            col, row = x//(CELL[0]*SHEET_SCALE), y//(CELL[1]*SHEET_SCALE)
            if 0 <= col < cols and 0 <= row < rows:
                self.stop_play()
                self.kind, self.pose = kind, row*cols+col
                self.context.set(kind.title())
                self.pick_kind()

    def refresh_canvas(self):
        if not self.project:
            return
        self.canvas.delete("all")
        view = checker(self.project.composite(self.kind, self.pose), EDITOR_SCALE, EDITOR_SCALE)
        self.photos["pose"] = ImageTk.PhotoImage(view, master=self)
        self.canvas.create_image(0, 0, image=self.photos["pose"], anchor="nw")
        if self.guides.get():
            for x in range(EDITOR_SCALE, view.width, EDITOR_SCALE):
                self.canvas.create_line(x, 0, x, view.height, fill="#7f93a8", stipple="gray50")
            for y in range(EDITOR_SCALE, view.height, EDITOR_SCALE):
                self.canvas.create_line(0, y, view.width, y, fill="#7f93a8", stipple="gray50")
            anchors = self.project.sheets[self.kind].poses[self.pose].anchors
            for name in ("head_top", "waist", "hand_near", "hand_far", "back", "ground"):
                if point := anchors.get(name):
                    x, y = ((v+.5)*EDITOR_SCALE for v in point)
                    color = "#c43d2c" if name == "head_top" else "#147b70"
                    self.canvas.create_oval(x-3, y-3, x+3, y+3, outline="#fffafa", fill=color)

    def refresh(self):
        if not self.project:
            return
        self.refresh_canvas()
        for kind, canvas in self.atlases.items():
            canvas.delete("all")
            view = checker(self.project.composite(kind), SHEET_SCALE, 8)
            self.photos[kind] = ImageTk.PhotoImage(view, master=self)
            canvas.create_image(0, 0, image=self.photos[kind], anchor="nw")
            cols, rows = KINDS[kind]
            for col in range(1, cols):
                x = col*CELL[0]*SHEET_SCALE
                canvas.create_line(x, 0, x, view.height, fill="#7f93a8")
            for row in range(1, rows):
                y = row*CELL[1]*SHEET_SCALE
                canvas.create_line(0, y, view.width, y, fill="#7f93a8")
            if kind == self.kind:
                x, y, right, bottom = self.project.sheets[kind].poses[self.pose].rect
                canvas.create_rectangle(x*SHEET_SCALE+1, y*SHEET_SCALE+1, right*SHEET_SCALE-1,
                                        bottom*SHEET_SCALE-1, outline="#245aca", width=2)
        sheet = self.project.sheets[self.kind]
        marker = " · unsaved" if self.project.dirty else ""
        self.location.set(f"{self.project.body_type.title()} · {self.kind.title()} · "
                          f"{_label(sheet.poses[self.pose], self.pose)}{marker}")

    def toggle_play(self):
        if not self.project:
            return
        if self.play_job:
            self.stop_play()
            return
        self.cancel_stamp()
        self.sequence = cycle_indices(self.kind, self.project.sheets[self.kind], self.pose)
        self.play_index = self.sequence.index(self.pose) if self.pose in self.sequence else 0
        self.play_button.configure(text="Pause")
        self.play_job = self.after(180, self.play_step)

    def play_step(self):
        self.play_index = (self.play_index+1) % len(self.sequence)
        self.pose = self.sequence[self.play_index]
        self.pose_picker.current(self.pose)
        self.refresh()
        self.play_job = self.after(180, self.play_step)

    def stop_play(self):
        if self.play_job:
            self.after_cancel(self.play_job)
            self.play_job = None
            self.play_button.configure(text="Play poses")

    def toggle_layer(self, key):
        if self.project:
            self.project.set_visible(key, self.visibility[key].get())
            self.refresh()

    def choose_color(self):
        from tkinter import colorchooser
        _, choice = colorchooser.askcolor(self.color, parent=self)
        if choice:
            self.color = choice
            r, g, b = ImageColor.getrgb(choice)
            text_color = "#131a24" if 299*r + 587*g + 114*b > 145000 else "#ffffff"
            self.swatch.configure(text=choice, background=choice, foreground=text_color)
            self.tool.set("brush")
            self.cancel_stamp()

    def cancel_stamp(self):
        self.stamp = None

    def _show_edit_layer(self):
        key = self.layer.get()
        if key not in self.project.visible:
            self.visibility[key].set(True)
            self.project.set_visible(key, True)
        return key

    @staticmethod
    def _pixel(event):
        x, y = event.x//EDITOR_SCALE, event.y//EDITOR_SCALE
        return (x, y) if 0 <= x < CELL[0] and 0 <= y < CELL[1] else None

    def press(self, event):
        point = self._pixel(event)
        if not self.project or point is None:
            return
        self.stop_play()
        layer = self._show_edit_layer()
        if self.stamp is not None:
            try:
                self.project.place_artwork(self.kind, self.pose, layer, self.stamp, *point)
                self.cancel_stamp()
                self.status.set(f"Placed PNG on {layer}.")
                self.refresh()
            except ValueError as exc:
                self.status.set(str(exc))
            return
        self.project.remember(self.kind, layer)
        self.last = point
        self.drag(event)

    def drag(self, event):
        point = self._pixel(event)
        if point is None or self.last is None:
            return
        color = (0, 0, 0, 0) if self.tool.get() == "eraser" else self.color
        self.project.paint(self.kind, self.pose, self.layer.get(), self.last, point, color)
        self.last = point
        self.refresh()

    def release(self, _event=None):
        self.last = None

    def import_sheet(self):
        if not self.project:
            return
        self.stop_play()
        path = filedialog.askopenfilename(parent=self, filetypes=[("PNG artwork", "*.png")])
        if path:
            try:
                artwork = read_artwork(Path(path), size=self.project.sheets[self.kind].size)
                key = self._show_edit_layer()
                self.project.import_sheet(self.kind, key, artwork)
                self.status.set(f"Added {Path(path).name} to {self.kind} {key}.")
                self.refresh()
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot import artwork: {exc}")

    def choose_stamp(self):
        if not self.project:
            return
        self.stop_play()
        path = filedialog.askopenfilename(parent=self, filetypes=[("PNG artwork", "*.png")])
        if path:
            try:
                self.stamp = read_artwork(Path(path), small=True)
                self.status.set(f"Click the pose to place {Path(path).name} at that pixel as its top left.")
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot import pose artwork: {exc}")

    def clear_pose(self):
        if self.project:
            self.stop_play()
            self.project.clear_pose(self.kind, self.pose, self.layer.get())
            self.refresh()

    def undo(self):
        if self.project:
            self.stop_play()
            if key := self.project.undo():
                self.status.set(f"Undid edit on {key[0]} {key[1]}.")
                self.refresh()

    def open_project(self):
        path = filedialog.askopenfilename(parent=self,
                                         filetypes=[("Custom body project", "*.ffbody")])
        if path:
            try:
                project, project_hash = load_project(path)
                if self.can_replace():
                    self.take_project(project, Path(path).resolve(), project_hash)
                    self.status.set(f"Opened {Path(path).name}.")
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot open project: {exc}")

    def output(self, title, filename, extension):
        self.project_dir.mkdir(parents=True, exist_ok=True)
        name = filedialog.asksaveasfilename(parent=self, title=title, initialdir=self.project_dir,
                                           initialfile=filename, defaultextension=extension,
                                           filetypes=[(title, f"*{extension}")])
        if not name:
            return None
        path = Path(name).resolve()
        if path.suffix.casefold() != extension or not path.is_relative_to(self.project_dir.resolve()):
            raise ValueError(f"Choose a {extension} file in the custom body projects folder.")
        return path

    def save(self, *, as_new=False):
        if not self.project:
            return False
        try:
            old_path = self.project_path
            allowed = old_path and old_path.is_relative_to(self.project_dir.resolve())
            path = old_path if allowed and not as_new else self.output(
                "Custom body project", f"{self.project.body_type}.ffbody", ".ffbody")
            if path is None:
                return False
            self.project_hash = save_project(self.project, path, previous_hash=(
                self.project_hash if path == old_path and not as_new else None))
            self.project_path = path
            self.status.set(f"Saved {path.name}.")
            self.refresh()
            return True
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot save project: {exc}")
            return False

    def export(self):
        if self.project:
            try:
                output = self.output("Custom sheet PNG", f"{self.project.body_type}-{self.kind}.png", ".png")
                if output:
                    image = self.project.composite(self.kind)
                    with output.open("xb") as file:
                        image.save(file, format="PNG")
                    self.status.set(f"Exported {output.name} with visible layers.")
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot export PNG: {exc}")

    def close(self):
        if self.can_replace():
            self.destroy()

    def destroy(self):
        self.stop_play()
        super().destroy()
