"""Inventory, equipment and pose preview in the Character Workshop."""
from pathlib import Path
import re
from tkinter import simpledialog

from PIL import Image, ImageDraw

from ..gui_stub import ImageTk, filedialog, messagebox, tk, ttk
from ..project.serialize import load_config, save_config
from .body_editor import FILE_ERRORS, _label, checker, cycle_indices
from .body_project import CELL, DEFAULT_TEMPLATES, BodyProject, load_templates
from .creator_bodies import starter_templates
from .creator_model import (
    CHARACTERS, Character, Equipped, export_sheet, open_character, save_character,
)
from . import retail_wardrobe
from .creator_model import lookup_item
from .starter_wardrobe import COLORS, INVENTORY, ITEMS, PRESETS, SKINS, SOURCE, search


class CreatorView(tk.Toplevel):
    def __init__(self, parent, *, pack=None, output_dir=CHARACTERS, reference_context=None):
        if pack is None and (DEFAULT_TEMPLATES / "Anchors.json").is_file():
            pack = DEFAULT_TEMPLATES
        self.templates = load_templates(pack) if pack is not None else starter_templates()
        super().__init__(parent)
        self.title("Character Workshop · Character Creator")
        self.geometry("1060x680")
        self.minsize(890, 600)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.output_dir = output_dir
        self.reference_context = reference_context
        self.character = self.new_character()
        self.path = self.checksum = self.play_job = None
        self.kind, self.pose, self.selection = "field", 0, None
        self.thumbnails = {}
        self.favorites = self._favorites(load_config())
        self.recent = []
        self._layout()
        self.refresh()
        self.bind("<Control-s>", lambda _event: self.save())

    def new_character(self):
        name = "standard" if "standard" in self.templates else next(iter(self.templates))
        return Character(BodyProject(name, self.templates[name]))

    @staticmethod
    def _picker(parent, values, callback, *, width=19):
        picker = ttk.Combobox(parent, values=tuple(values), state="readonly", width=width)
        picker.bind("<<ComboboxSelected>>", callback)
        return picker

    @staticmethod
    def _favorites(config):
        favorites = config.get("creator_favorites", [])
        if not isinstance(favorites, list):
            return set()
        retail = retail_wardrobe.inventory()
        return {key for key in favorites if isinstance(key, str) and (key in INVENTORY or key in retail)}

    def _layout(self):
        toolbar = ttk.Frame(self, padding=(12, 8))
        toolbar.pack(fill="x")
        for title, action in (("New", self.new), ("Open…", self.open), ("Load body pack…", self.load_pack),
                              ("Save", self.save), ("Save As…", lambda: self.save(as_new=True)),
                              ("Export PNG…", self.export), ("Undo", self.undo), ("Redo", self.redo),
                              ("Source references…", self.open_references)):
            ttk.Button(toolbar, text=title, command=action).pack(side="left", padx=(0, 5))

        self._main_panel()

    def open_references(self):
        from .source_reference_view import SourceReferenceView
        from .tab import CharacterWorkshopTab

        report, path = self.reference_context() if self.reference_context else (None, None)
        SourceReferenceView(self, CharacterWorkshopTab._display, report=report, path=path)

    def _main_panel(self):
        main = ttk.Frame(self, padding=(12, 0, 12, 0))
        main.pack(fill="both", expand=True)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        main.columnconfigure(2, weight=2)
        equipped = ttk.LabelFrame(main, text="Character", padding=8)
        equipped.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._equipment_panel(equipped)
        preview = ttk.LabelFrame(main, text="Pose preview", padding=8)
        preview.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        self._preview_panel(preview)
        inventory = ttk.LabelFrame(main, text="Inventory", padding=8)
        inventory.grid(row=0, column=2, sticky="nsew")
        self._inventory_panel(inventory)

        self.status = tk.StringVar(value="Select an inventory item to equip it.")
        ttk.Label(self, textvariable=self.status, wraplength=860).pack(fill="x", padx=12, pady=8)

    def _equipment_panel(self, pane):
        ttk.Label(pane, text="Name").pack(anchor="w")
        self.name = ttk.Entry(pane, width=22)
        self.name.pack(fill="x", pady=(0, 5))
        self.name.bind("<FocusOut>", self.rename_character)
        self.name.bind("<Return>", self.rename_character)
        ttk.Label(pane, text="Body type").pack(anchor="w")
        self.body_box = self._picker(pane, self.templates, self.change_body)
        self.body_box.pack(fill="x", pady=(0, 5))
        ttk.Label(pane, text="Body palette").pack(anchor="w")
        self.skin_box = self._picker(pane, SKINS, self.change_skin)
        self.skin_box.pack(fill="x", pady=(0, 5))
        ttk.Label(pane, text="Outfit preset").pack(anchor="w")
        self.preset_box = self._picker(pane, PRESETS, self.apply_preset)
        self.preset_box.pack(fill="x", pady=(0, 8))

        ttk.Label(pane, text="Equipped").pack(anchor="w")
        self.equipped = ttk.Treeview(pane, show="tree", selectmode="browse", height=11)
        self.equipped.column("#0", width=195, minwidth=115)
        self.equipped.pack(fill="both", expand=True)
        self.equipped.bind("<<TreeviewSelect>>", self.select_equipped)
        actions = ttk.Frame(pane)
        actions.pack(fill="x", pady=(5, 0))
        ttk.Button(actions, text="Remove", command=self.remove_item).pack(side="left")
        ttk.Button(actions, text="Clear outfit", command=self.clear).pack(side="right")

    def _preview_panel(self, pane):
        kinds = ttk.Frame(pane)
        kinds.pack(fill="x")
        self.kind_var = tk.StringVar(value=self.kind)
        for kind in ("field", "battle"):
            ttk.Radiobutton(kinds, text=kind.title(), value=kind, variable=self.kind_var,
                            command=self.change_kind).pack(side="left", padx=(0, 6))
        self.pose_box = self._picker(pane, (), self.change_pose, width=25)
        self.pose_box.pack(fill="x", pady=(4, 6))

        tools = ttk.Frame(pane)
        tools.pack(fill="x")
        self.play_button = ttk.Button(tools, text="Play", command=self.toggle_play)
        self.play_button.pack(side="left")
        self.zoom = self._picker(tools, ("6×", "10×", "14×"), self.render_preview, width=4)
        self.zoom.current(1)
        self.zoom.pack(side="right")
        self.show_sheet = tk.BooleanVar()
        ttk.Checkbutton(tools, text="Full sheet", variable=self.show_sheet,
                        command=self.toggle_sheet).pack(side="left", padx=4)
        self.photo_label = ttk.Label(pane, anchor="center")
        self.photo_label.pack(fill="both", expand=True, pady=8)
        self.coverage = tk.StringVar()
        ttk.Label(pane, textvariable=self.coverage, wraplength=255).pack(fill="x")

    def _inventory_panel(self, pane):
        filters = ttk.Frame(pane)
        filters.pack(fill="x")
        retail = retail_wardrobe.load()
        categories = ("All categories", *dict.fromkeys(item.category for item in (*ITEMS, *retail)))
        self.category = self._picker(filters, categories, self.refresh_inventory, width=15)
        self.outfit = self._picker(filters, ("All wardrobes", *PRESETS, *dict.fromkeys(item.outfit for item in retail)),
                                   self.refresh_inventory, width=19)
        for box in (self.category, self.outfit):
            box.current(0)
            box.pack(side="left", fill="x", expand=True, padx=(0, 4))

        searchbar = ttk.Frame(pane)
        searchbar.pack(fill="x", pady=5)
        ttk.Label(searchbar, text="Search").pack(side="left", padx=(0, 5))
        self.query = tk.StringVar()
        ttk.Entry(searchbar, textvariable=self.query).pack(side="left", fill="x", expand=True)
        self.query.trace_add("write", self.refresh_inventory)
        self.collection = self._picker(searchbar, ("All items", "Favorites", "Recent"), self.refresh_inventory,
                                       width=10)
        self.collection.current(0)
        self.collection.pack(side="right", padx=(5, 0))

        list_panel = ttk.Frame(pane)
        list_panel.pack(fill="both", expand=True)
        ttk.Style(pane).configure("Creator.Treeview", rowheight=51)
        self.inventory = ttk.Treeview(list_panel, columns=("category",), style="Creator.Treeview",
                                      height=7, selectmode="browse")
        self.inventory.heading("#0", text="Item")
        self.inventory.heading("category", text="Category")
        self.inventory.column("#0", width=212, minwidth=110)
        self.inventory.column("category", width=78, minwidth=70, stretch=False)
        self.inventory.tag_configure("equipped", foreground="#17493d", background="#e0f2e9")
        scroll = ttk.Scrollbar(list_panel, orient="vertical", command=self.inventory.yview)
        self.inventory.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.inventory.pack(side="left", fill="both", expand=True)
        self.inventory.bind("<<TreeviewSelect>>", self.select_inventory)
        self.inventory.bind("<ButtonRelease-1>", self.click_inventory)
        self.inventory.bind("<Return>", self.select_inventory)

        self.item_summary = tk.StringVar(value=SOURCE)
        ttk.Label(pane, textvariable=self.item_summary, wraplength=300).pack(fill="x", pady=(6, 3))
        options = ttk.Frame(pane)
        options.pack(fill="x")
        ttk.Label(options, text="Palette").pack(side="left")
        self.variant = self._picker(options, (), self.change_variant, width=12)
        self.variant.pack(side="left", padx=4)
        self.item_name_button = ttk.Button(options, text="Rename item…", command=self.rename_item)
        self.item_name_button.pack(side="right")
        self.favorite_button = ttk.Button(options, text="Favorite", command=self.toggle_favorite)
        self.favorite_button.pack(side="right", padx=(0, 4))
        fit = ttk.Frame(pane)
        fit.pack(fill="x", pady=(5, 0))
        ttk.Label(fit, text="Fit offset").pack(side="left", padx=(0, 4))
        self.offset = []
        for axis in ("X", "Y"):
            ttk.Label(fit, text=axis).pack(side="left", padx=(0, 3))
            entry = ttk.Spinbox(fit, from_=-8, to=8, width=4, command=self.change_offset)
            entry.pack(side="left", padx=(0, 4))
            entry.bind("<Return>", self.change_offset)
            self.offset.append(entry)
        self.fit_button = ttk.Button(fit, text="Apply", command=self.change_offset)
        self.fit_button.pack(side="left")
        self.edit_button = ttk.Button(fit, text="Edit pose…", command=self.edit_pose)
        self.edit_button.pack(side="right")

    def refresh(self):
        self.name.delete(0, "end")
        self.name.insert(0, self.character.name)
        body = self.character.body.body_type
        self.body_box.configure(values=tuple(dict.fromkeys((*self.templates, body))))
        self.body_box.set(body)
        self.skin_box.set(self.character.skin)
        self.refresh_equipped()
        self.refresh_poses()
        self.refresh_inventory()
        self.refresh_item()

    def refresh_equipped(self):
        self.equipped.delete(*self.equipped.get_children())
        for part in self.character.equipped:
            self.equipped.insert("", "end", iid=part.key, text=self.character.label(part.key))
        if self.selection and self.equipped.exists(self.selection):
            self.equipped.selection_set(self.selection)

    def thumbnail(self, item):
        key = self.character.body, item.key
        if key not in self.thumbnails:
            kind = "battle" if retail_wardrobe.is_retail(item) else "field"
            atlas = self.character.item_art(kind, Equipped(item.key, item.variants[0]))[0]
            rect = self.character.body.sheets[kind].poses[0].rect
            cell = atlas.crop(rect)
            thumb = Image.new("RGBA", (36, 44))
            if bounds := cell.getbbox():
                art = cell.crop(bounds)
                scale = min(3, 32 // art.width, 40 // art.height)
                art = art.resize((art.width*scale, art.height*scale), Image.Resampling.NEAREST)
                thumb.alpha_composite(art, ((thumb.width-art.width)//2, (thumb.height-art.height)//2))
            self.thumbnails[key] = ImageTk.PhotoImage(checker(thumb, 1, 6), master=self)
        return self.thumbnails[key]

    def refresh_inventory(self, *_):
        category = self.category.get() if self.category.current() else None
        outfit = self.outfit.get() if self.outfit.current() else None
        query = self.query.get()
        current = self.inventory.yview()[0]
        self.inventory.delete(*self.inventory.get_children())
        results = search(category, query, outfit) + retail_wardrobe.search(category, query, outfit)
        if query:
            named = (item for item in (*search(category, outfit=outfit), *retail_wardrobe.search(category, outfit=outfit))
                     if item.key in self.character.names)
            results.extend(item for item in named if item not in results and all(
                term in self.character.label(item.key).casefold() for term in query.casefold().split()))
        collection = self.collection.get()
        if collection == "Favorites":
            results = [item for item in results if item.key in self.favorites]
        elif collection == "Recent":
            result_keys = {item.key for item in results}
            results = [lookup_item(key) for key in self.recent if key in result_keys]
        active = {part.key for part in self.character.equipped}
        for item in results:
            label = self.character.label(item.key)
            if item.key in self.favorites:
                label += "  ★"
            self.inventory.insert("", "end", iid=item.key, text=label,
                                  image=self.thumbnail(item), values=(item.category,),
                                  tags=("equipped",) if item.key in active else ())
        if self.inventory.get_children():
            self.inventory.yview_moveto(current)
        retail = len(retail_wardrobe.load())
        self.item_summary.set(f"{len(results)} of {len(INVENTORY) + retail} items · {SOURCE}"
                              + (f" + {retail} retail reference items (export into local/ only)" if retail else ""))

    def refresh_item(self):
        part = self.selected_part()
        self.variant.configure(values=part.item.variants if part else (),
                               state="readonly" if part else "disabled")
        self.variant.set(part.variant if part else "")
        for i, entry in enumerate(self.offset):
            entry.configure(state="normal")
            entry.set(str(part.offset[i]) if part else "")
            entry.configure(state="normal" if part else "disabled")
        for button in (self.fit_button, self.item_name_button, self.edit_button):
            button.configure(state="normal" if part else "disabled")
        self.favorite_button.configure(state="normal" if part else "disabled",
                                       text="Unfavorite" if part and part.key in self.favorites else "Favorite")

    def refresh_poses(self):
        sheet = self.character.body.sheets[self.kind]
        self.pose_box.configure(values=[_label(pose, i) for i, pose in enumerate(sheet.poses)])
        self.pose_box.current(self.pose)
        self.render_preview()

    def render_preview(self, *_):
        sheet = self.show_sheet.get()
        zoom = (2 if self.kind == "field" else 3) if sheet else int(self.zoom.get()[:-1])
        art = self.character.composite(self.kind, None if sheet else self.pose)
        self.photo = ImageTk.PhotoImage(checker(art, zoom, 8 if sheet else zoom), master=self)
        self.photo_label.configure(image=self.photo)
        misses = self.character.missing(self.kind, self.pose)
        gaps = sum(bool(self.character.missing(self.kind, i))
                   for i in range(len(self.character.body.sheets[self.kind].poses)))
        summary = f"{gaps} of {len(self.character.body.sheets[self.kind].poses)} poses have missing items."
        if not sheet and misses:
            summary += "\nMissing here  " + ", ".join(misses)
        self.coverage.set(summary)

    def changed(self):
        self.refresh_equipped()
        self.refresh_item()
        self.render_preview()
        active = {part.key for part in self.character.equipped}
        for key in self.inventory.get_children():
            self.inventory.item(key, tags=("equipped",) if key in active else ())

    def select_inventory(self, _event=None):
        selected = self.inventory.selection()
        if selected:
            self.selection = selected[0]
            self.character.equip(self.selection)
            self.recent = [self.selection, *(key for key in self.recent if key != self.selection)]
            self.status.set(f"Equipped {self.character.label(self.selection)}.")
            self.changed()
            if self.collection.get() == "Recent":
                self.refresh_inventory()

    def click_inventory(self, event):
        # A click on a row that was already selected can re-equip a removed item.
        row = self.inventory.identify_row(event.y)
        if row in self.inventory.selection() and row not in {part.key for part in self.character.equipped}:
            self.select_inventory()

    def select_equipped(self, _event=None):
        selected = self.equipped.selection()
        if selected:
            self.selection = selected[0]
            self.refresh_item()

    def selected_part(self):
        return next((part for part in self.character.equipped if part.key == self.selection), None)

    def change_variant(self, _event=None):
        if part := self.selected_part():
            self.character.equip(part.key, self.variant.get())
            self.changed()

    def change_offset(self, _event=None):
        if part := self.selected_part():
            try:
                self.character.set_offset(part.key, *(int(entry.get()) for entry in self.offset))
            except ValueError:
                self.status.set("Enter whole pixel offsets from −8 to 8.")
                return
            self.changed()

    def edit_pose(self):
        if part := self.selected_part():
            self.stop_play()
            PoseCorrection(self, part)

    def toggle_favorite(self):
        if part := self.selected_part():
            try:
                config = load_config()
                favorites = self._favorites(config) ^ {part.key}
                config["creator_favorites"] = sorted(favorites)
                save_config(config)
            except OSError as exc:
                self.status.set(f"Cannot save Favorites. {exc}")
                return
            self.favorites = favorites
            self.refresh_inventory()
            self.refresh_item()

    def rename_character(self, _event=None):
        try:
            self.character.rename(self.name.get())
        except ValueError as exc:
            self.status.set(str(exc))
            return False
        return True

    def rename_item(self):
        if part := self.selected_part():
            name = simpledialog.askstring("Rename item", "Name in this character project",
                                          initialvalue=self.character.label(part.key), parent=self)
            if name is not None:
                try:
                    self.character.rename_item(part.key, name)
                    self.refresh()
                except ValueError as exc:
                    self.status.set(str(exc))

    def change_skin(self, _event=None):
        self.character.set_skin(self.skin_box.get())
        self.render_preview()

    def change_body(self, _event=None):
        name = self.body_box.get()
        if name != self.character.body.body_type:
            self.character.set_body(BodyProject(name, self.templates[name]))
            self.refresh()

    def change_kind(self):
        self.stop_play()
        self.kind, self.pose = self.kind_var.get(), 0
        self.refresh_poses()

    def change_pose(self, _event=None):
        self.stop_play()
        self.pose = self.pose_box.current()
        self.render_preview()

    def toggle_sheet(self):
        self.stop_play()
        self.play_button.configure(state="disabled" if self.show_sheet.get() else "normal")
        self.render_preview()

    def toggle_play(self):
        if self.play_job is not None:
            self.stop_play()
            return
        cycle = cycle_indices(self.kind, self.character.body.sheets[self.kind], self.pose)
        start = cycle.index(self.pose) if self.pose in cycle else 0
        self.play_button.configure(text="Pause")
        self.play(cycle, start)

    def play(self, cycle, position):
        self.pose = cycle[position]
        self.pose_box.current(self.pose)
        self.render_preview()
        self.play_job = self.after(155, self.play, cycle, (position + 1) % len(cycle))

    def stop_play(self):
        if self.play_job is not None:
            self.after_cancel(self.play_job)
            self.play_job = None
        self.play_button.configure(text="Play")

    def apply_preset(self, _event=None):
        self.character.preset(self.preset_box.get())
        self.preset_box.set("")
        self.changed()

    def remove_item(self):
        if part := self.selected_part():
            self.character.remove(part.key)
            self.changed()

    def clear(self):
        self.character.clear()
        self.changed()

    def undo(self):
        self.character.undo()
        self.refresh()

    def redo(self):
        self.character.redo()
        self.refresh()

    def discard(self):
        return not self.character.dirty or messagebox.askyesno(
            "Discard changes?", "Discard unsaved character changes?", parent=self)

    def new(self):
        if self.discard():
            self._open(self.new_character(), None, None)

    def _open(self, character, path, checksum):
        self.stop_play()
        self.character, self.path, self.checksum = character, path, checksum
        self.thumbnails.clear()
        self.pose, self.selection = 0, None
        self.refresh()

    def load_pack(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Blank body pack", "*.zip *.json")])
        if path:
            try:
                pack = load_templates(path)
                self.templates = pack
                name = self.character.body.body_type
                if name in pack:
                    self.character.set_body(BodyProject(name, pack[name]))
                self.refresh()
                self.status.set(f"Loaded {len(self.templates)} custom body types. Choose one in Body type.")
            except FILE_ERRORS as exc:
                self.status.set(f"Cannot load the body pack. {exc}")

    def open(self):
        if self.discard():
            path = filedialog.askopenfilename(parent=self, initialdir=self.output_dir,
                                              filetypes=[("Custom projects", "*.ffchar *.ffbody")])
            if path:
                try:
                    character, checksum = open_character(path)
                    self._open(character, Path(path) if checksum else None, checksum)
                    self.status.set(f"Opened {Path(path).name}.")
                except FILE_ERRORS as exc:
                    self.status.set(f"Cannot open the project. {exc}")

    def _destination(self, suffix, title):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", self.character.name).strip("-") or "character"
        if suffix == ".png":
            stem += "-" + self.kind
        path = filedialog.asksaveasfilename(parent=self, title=title, initialdir=self.output_dir,
                                            initialfile=stem + suffix, defaultextension=suffix,
                                            filetypes=[(title, "*" + suffix)])
        if not path:
            return None
        path = Path(path)
        if path.suffix.casefold() != suffix:
            raise ValueError(f"Use the {suffix} extension.")
        return path

    def save(self, *, as_new=False):
        if not self.rename_character():
            return
        try:
            path = self._destination(".ffchar", "Save custom character") if as_new or self.path is None else self.path
            if path:
                previous = self.checksum if not as_new and path == self.path else None
                self.checksum = save_character(self.character, path, previous_hash=previous)
                self.path = path
                self.status.set(f"Saved {path.name}.")
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot save the project. {exc}")

    def export(self):
        if not self.rename_character():
            return
        try:
            path = self._destination(".png", f"Export {self.kind} sheet")
            if path:
                export_sheet(self.character, self.kind, path)
                self.status.set(f"Exported {path.name}. {self.coverage.get().splitlines()[0]}")
        except FILE_ERRORS as exc:
            self.status.set(f"Cannot export the sheet. {exc}")

    def close(self):
        if self.discard():
            self.destroy()

    def destroy(self):
        self.stop_play()
        super().destroy()


class PoseCorrection(tk.Toplevel):
    """Edit just the selected custom item, palette, offset and pose."""

    SCALE = 13

    def __init__(self, view, part):
        super().__init__(view)
        self.transient(view)
        self.title("Edit equipped item pose")
        self.view, self.part = view, part
        self.kind, self.pose = view.kind, view.pose
        self.artwork = view.character.pose_art(self.kind, part, self.pose)
        self.color = tk.StringVar(value=COLORS[part.variant][0])
        self.last = None

        pane = ttk.Frame(self, padding=10)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text=view.character.label(part.key)).pack(anchor="w")
        ttk.Label(pane, text=f"{part.variant} · {self.kind.title()} · {view.pose_box.get()}").pack(anchor="w")
        self.canvas = tk.Canvas(pane, width=CELL[0]*self.SCALE, height=CELL[1]*self.SCALE,
                                highlightthickness=0, cursor="crosshair")
        self.canvas.pack(pady=5)
        self.image = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<ButtonPress-1>", self.draw)
        self.canvas.bind("<B1-Motion>", self.draw)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        colors = ttk.Frame(pane)
        colors.pack(fill="x")
        for shade in COLORS[part.variant]:
            tk.Radiobutton(colors, image=self.swatch(shade), indicatoron=False, value=shade,
                           variable=self.color, selectcolor="#b7c8db").pack(side="left")
        ttk.Radiobutton(colors, text="Erase", value="", variable=self.color).pack(side="left")
        actions = ttk.Frame(pane)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Reset pose", command=lambda: self.finish(None)).pack(side="left")
        ttk.Button(actions, text="Apply", command=lambda: self.finish(self.artwork)).pack(side="right")
        ttk.Button(actions, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        self.render()
        self.wait_visibility()
        self.grab_set()

    def swatch(self, shade):
        if not hasattr(self, "_swatches"):
            self._swatches = []
        photo = ImageTk.PhotoImage(Image.new("RGB", (22, 16), shade), master=self)
        self._swatches.append(photo)
        return photo

    def render(self):
        guide = self.view.character.body.composite(self.kind, self.pose)
        guide.putalpha(guide.getchannel("A").point(lambda value: value // 4))
        guide.alpha_composite(self.artwork)
        self.photo = ImageTk.PhotoImage(checker(guide, self.SCALE, self.SCALE), master=self)
        self.canvas.itemconfigure(self.image, image=self.photo)

    def draw(self, event):
        point = event.x // self.SCALE, event.y // self.SCALE
        if not (0 <= point[0] < CELL[0] and 0 <= point[1] < CELL[1]):
            self.last = None
            return
        color = self.color.get() or (0, 0, 0, 0)
        ImageDraw.Draw(self.artwork).line((self.last or point, point), fill=color)
        self.last = point
        self.render()

    def release(self, _event):
        self.last = None

    def finish(self, artwork):
        self.view.character.override_pose(self.kind, self.part, self.pose, artwork)
        self.view.changed()
        self.destroy()
