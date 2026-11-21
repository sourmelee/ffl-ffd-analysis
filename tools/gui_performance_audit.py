"""Local GUI construction/refresh audit against loaded retail data (no asset writes).

Runs a withdrawn Tk root, so timings measure decoding/widget work rather than a
human interaction benchmark. Optional source switches include the old gallery paths.
"""
import argparse
import importlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABS = {
    "Characters": ("ffd.characters.tab", "CharacterTab"),
    "Animation": ("ffd.animation.tab", "AnimationTab"),
    "Battle Effects": ("ffd.battle_effects.tab", "BattleEffectTab"),
    "Effect Player": ("ffd.effects.tab", "EffectPlayerTab"),
    "Backgrounds": ("ffd.backgrounds.tab", "BackgroundTab"),
    "Tilesets": ("ffd.tilesets.tab", "TilesetTab"),
    "Monsters": ("ffd.monsters.tab", "MonsterTab"),
    "Items": ("ffd.items.tab", "ItemTab"),
    "Abilities": ("ffd.abilities.tab", "AbilityTab"),
    "Jobs": ("ffd.jobs.tab", "JobTab"),
    "Text": ("ffd.text.tab", "TextTab"),
    "Cross Reference": ("ffd.cross_ref.tab", "CrossRefTab"),
    "Data Browser": ("ffd.browser.tab", "DataBrowserTab"),
    "Script Tools": ("ffd.scripts_view.tab", "ScriptToolsTab"),
}


def loaded_data():
    from ffd.data.ffdata import FFData
    from ffd.containers import parse_sp
    from ffd.ports.android import FolderFiles
    from ffd.ports.session import slot_label
    root = Path(__file__).resolve().parents[2]
    data = FFData()
    for sp in sorted((root/"Mobile/Scratchpads").glob("*.sp")):
        label = slot_label(sp.stem)
        data.sp_slots[label] = parse_sp(sp)
        data.sp_paths[label] = str(sp)
    proper = root/"Android/proper_obb"
    if proper.is_dir():
        data.obb_files = FolderFiles(proper)
        data.obb_path = str(proper)
    return data


def widget_count(widget):
    return 1 + sum(widget_count(c) for c in widget.winfo_children())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tabs", nargs="*", choices=list(TABS), default=list(TABS))
    p.add_argument("--out", default="reports/gui_performance.json")
    p.add_argument("--preview",action="store_true",help="Open a review workspace with local data; do not restore/save user projects")
    a = p.parse_args()
    import tkinter as tk
    data = loaded_data()
    if a.preview:
        from ffd.gui_core.app import FFDApp
        from ffd.characters.tab import CharacterTab
        class PreviewApp(FFDApp):
            def _maybe_auto_load_last_project(self):
                pass
        app = PreviewApp()
        app.title("FFOracle graphics review")
        app.data.sp_slots,app.data.sp_paths = data.sp_slots,data.sp_paths
        app.data.obb_files,app.data.obb_path = data.obb_files,data.obb_path
        app.data._notify()
        app.open_view(CharacterTab)
        app.mainloop()
        return
    result = {"method": "withdrawn Tk; loaded six SPs and proper_obb; construction plus idle callbacks",
              "tabs": []}
    for name in a.tabs:
        root = tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        module, cls = TABS[name]
        row = {"tab": name}
        try:
            ctor = getattr(importlib.import_module(module), cls)
            t0 = time.perf_counter()
            tab = ctor(root, data)
            tab.pack(fill="both", expand=True)
            root.update_idletasks()
            row["construct_ms"] = round((time.perf_counter()-t0)*1000, 2)
            row["widgets"] = widget_count(tab)
            for attr, value in (("src", "android"), ("src_var", "Mobile")):
                var = getattr(tab, attr, None)
                if var is not None:
                    var.set(value)
                    t0 = time.perf_counter()
                    tab.on_data_change()
                    root.update_idletasks()
                    row["switch_"+value+"_ms"] = round((time.perf_counter()-t0)*1000, 2)
            row["callback_errors"] = errors
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            root.destroy()
        result["tabs"].append(row)
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
