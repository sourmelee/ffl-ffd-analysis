"""Per-recipe sharing and reversible colour adaptation in Sprite Converter."""
from copy import deepcopy

from ..gui_stub import tk, ttk, messagebox
from .matching import source_chapter


def editor_key(editor):
    pick = editor._get_current_mobile_pick() or {}
    identity = source_chapter(getattr(editor.data, "sp_paths", {}), pick.get("sp_slot"))
    return [identity, pick.get("cpk_entry"), int(editor._tileset_variant_idx or 0), editor._tileset_mc_id]


def editor_metadata(editor):
    """New edits default to their actual source file; never carry options to another pick."""
    key = editor_key(editor)
    spec = editor._spec if editor._spec is not None else {}
    editor._spec = spec
    if spec.get("_settings_key") != key:
        spec["_settings_key"] = key
        spec["sharing"] = {"mode": "source", "owner": key[0]}
        spec.setdefault("android_target", {})["palette_adaptation"] = {"mode": "none", "strength": 100}
    return {"sharing": deepcopy(spec["sharing"]),
            "palette_adaptation": deepcopy(spec.get("android_target", {}).get("palette_adaptation") or {"mode": "none"})}


def restore_editor_settings(editor, build):
    spec = editor._spec
    spec["_settings_key"] = editor_key(editor)
    spec["sharing"] = deepcopy(build.get("sharing") or {"mode": "legacy"})
    spec.setdefault("android_target", {})["palette_adaptation"] = deepcopy(
        build.get("palette_adaptation") or {"mode": "none", "strength": 100})
    if hasattr(editor, "_t_palette_strategy"):
        editor._t_palette_strategy.set("native")


def check_destination(data, chapter, entry, variant, mc_id):
    """The legacy store has one destination per key: refuse silent destruction."""
    from ..maps.mc_overrides import get_tileset_build, tileset_build_mc_id
    old = get_tileset_build(data, chapter, entry, variant)
    target = tileset_build_mc_id(old) if old else None
    if target is not None and mc_id is not None and target != mc_id:
        raise ValueError(f"This saved recipe belongs to mc{target}_{variant}. "
                         "Load it in Manage overrides to inspect it before removing or replacing it.")


def open_settings(editor):
    if not editor._get_current_mobile_pick():
        messagebox.showinfo("Tileset settings", "Select a Mobile tileset first.")
        return
    initial = editor_metadata(editor)
    key = editor_key(editor)
    win = tk.Toplevel(editor)
    win.title(f"Tileset settings · {key[0]} cpk{key[1]} → mc{key[3]}_{key[2]}")
    win.transient(editor.winfo_toplevel())
    win.geometry("640x570")
    win.minsize(580, 520)
    buttons = ttk.Frame(win)
    buttons.pack(side="bottom", fill="x", padx=12, pady=12)
    body = ttk.Frame(win, padding=12)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="Where should this saved recipe apply?").pack(anchor="w")
    modes = {"This source only": "source", "Selected sources": "selected", "Legacy shared inheritance": "legacy"}
    sharing = initial["sharing"]
    scope = tk.StringVar(value=next((label for label, value in modes.items() if value == sharing.get("mode")), "This source only"))
    combo = ttk.Combobox(body, textvariable=scope, values=list(modes), state="readonly")
    combo.pack(fill="x", pady=6)
    ttk.Label(body, text=f"Source file identity: {key[0]} (always included)").pack(anchor="w")
    ttk.Label(body, text="Additional loaded sources (Ctrl-click to select):").pack(anchor="w", pady=(8, 0))
    sources = sorted({source_chapter(getattr(editor.data, "sp_paths", {}), slot)
                      for slot, files in editor.data.sp_slots.items() if files} | set(sharing.get("chapters", [])))
    chapters = tk.Listbox(body, selectmode="extended", exportselection=False, height=6)
    chapters.pack(fill="x", pady=4)
    for i, name in enumerate(sources):
        chapters.insert("end", name)
        if name in sharing.get("chapters", []):
            chapters.selection_set(i)
    def enable_sources(*_):
        chapters.configure(state="normal" if modes[scope.get()] == "selected" else "disabled")
    combo.bind("<<ComboboxSelected>>", enable_sources)
    enable_sources()
    ttk.Label(body, text="Sharing permits recipe reuse; it does not confirm that two sheets match.",
              foreground="#765200", wraplength=580).pack(anchor="w", pady=5)
    ttk.Separator(body).pack(fill="x", pady=8)
    adaptation = initial["palette_adaptation"]
    enabled = tk.BooleanVar(value=adaptation.get("mode") == "nearest_android")
    ttk.Checkbutton(body, text="Adapt Mobile colors toward the Android palette", variable=enabled).pack(anchor="w")
    row = ttk.Frame(body)
    row.pack(fill="x", pady=6)
    ttk.Label(row, text="Strength (%):").pack(side="left")
    strength = tk.StringVar(value=str(adaptation.get("strength", 100)))
    ttk.Spinbox(row, from_=0, to=100, textvariable=strength, width=6).pack(side="left", padx=8)
    ttk.Label(body, text="Nearest RGB color blending. Alpha, cell layout, saved palette colors and Android fill stay intact. "
              "Apply to compare the preview; disable to restore Mobile colors. Save tileset build to keep these choices.",
              wraplength=580).pack(anchor="w", pady=5)

    def apply():
        if editor_key(editor) != key:
            messagebox.showinfo("Selection changed", "Reopen settings for the currently selected tileset.", parent=win)
            return
        try:
            amount = int(strength.get())
            if not 0 <= amount <= 100:
                raise ValueError()
        except ValueError:
            messagebox.showerror("Invalid strength", "Enter a whole number from 0 to 100.", parent=win)
            return
        editor._spec["sharing"] = {"mode": modes[scope.get()], "owner": key[0],
                                   "chapters": [sources[i] for i in chapters.curselection()]}
        editor._spec.setdefault("android_target", {})["palette_adaptation"] = {
            "mode": "nearest_android" if enabled.get() else "none", "strength": amount}
        if hasattr(editor, "_t_palette_strategy"):
            editor._t_palette_strategy.set("native")
        editor._draw_preview_tileset()
        editor._status.config(text="Tileset settings applied to preview. Save tileset build to keep them.")
    ttk.Button(buttons, text="Apply to preview", command=apply).pack(side="left")
    ttk.Button(buttons, text="Close", command=win.destroy).pack(side="right")
    return win
