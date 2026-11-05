"""Review coverage of tiles actually used by the displayed Android layers.

Transparent-on-both cells and clear tile words are not gaps. A flagged gap is
a review candidate, not proof of lost art or historical sheet equivalence.
"""
from collections import Counter
from pathlib import Path
import struct

from ..gui_stub import tk, ttk
from ..sprites.mobile_tile_to_android import load_android_mc_png
from .cell_inspection import crop_tile


COLORS = {"gap": "#ff36df", "missing": "#ff36df", "warning": "#ffe14a",
          "animation": "#39d9ed", "android": "#ffad33"}


def animated_tiles(obb, mc):
    capk = next((blob for name, blob in obb.items() if Path(name).name == "capk.dat"), None)
    if capk is None or mc is None or mc < 0:
        return None
    from ..field.chips import ChipWorld, load_chip_attribute
    try:
        world = ChipWorld(1, 1, [])
        load_chip_attribute(world, capk, 0, mc)
        return {tile for tile, rec in enumerate(world.records[0][:world.tinfo[0][3]]) if rec[3] or rec[10]}
    except (IndexError, struct.error, ValueError, TypeError):
        return None


def classify_tile(original, replacement, details=None, *, animated=False, method=None):
    if replacement is None:
        category, reason = "missing", "Mobile sheet or tile unavailable"
    elif details and any(s["source"].get("platform") == "android" for s in details["contributors"]):
        category, reason = "android", details["action"] + " (Android artwork remains)"
    elif replacement.getchannel("A").getbbox() is None:
        if original is None:
            category, reason = "warning", "Transparent replacement; Android reference unavailable"
        elif original.getchannel("A").getbbox() is None:
            return None
        else:
            category, reason = "gap", "Transparent replacement where Android has visible artwork"
    elif details and details.get("warnings"):
        category, reason = "warning", "; ".join(details["warnings"])
    elif method in ("aggregate", "numeric_fallback"):
        category, reason = "unverified", "Cross-source or numeric binding needs review"
    else:
        return None
    if animated and category in ("gap", "missing", "warning"):
        category, reason = "animation", reason + "; animated chip: static preview is inconclusive"
    if method in ("aggregate", "numeric_fallback") and category != "unverified":
        reason += "; binding is unverified"
    return {"category": category, "reason": reason}


def review_map(context, provider, obb):
    """Use exactly the captured slot routing, overrides and visible planes."""
    parsed = context.get("parsed") or {}
    if "resolve_cell" not in context:
        return []
    originals, sheets, records, classifications = {}, {}, {}, {}
    groups = {}
    for layer, plane in enumerate(parsed.get("layers", [])):
        for index, (mc_type, hb, tile) in enumerate(plane):
            if index >= parsed["w"] * parsed["h"] or (hb == 0 and tile == 0):
                continue
            requested = context["resolve_cell"](mc_type, hb)
            target = context.get("overrides", {}).get(requested, requested)
            key = (target, tile)
            if key not in classifications:
                mc, variant = target
                if target not in originals:
                    original = load_android_mc_png(obb, mc, variant)
                    originals[target] = original if original is not None else load_android_mc_png(obb, mc, 0)
                    sheets[target] = provider(mc, variant)
                if mc not in records:
                    records[mc] = animated_tiles(obb, mc)
                animated = tile in (records[mc] or set())
                replacement = crop_tile(sheets[target], tile, 32)
                trace = getattr(provider, "provenance", {}).get(target)
                details = None
                if trace is not None and sheets[target] is not None:
                    columns = sheets[target].width // trace.target_size[0]
                    details = trace.describe(tile % columns, tile // columns) if columns else None
                binding = getattr(provider, "resolutions", {}).get(target)
                classifications[key] = classify_tile(
                    crop_tile(originals[target], tile, context.get("tile_size", 32)), replacement, details,
                    animated=animated, method=binding.method if binding else None)
            issue = classifications[key]
            if issue:
                group_key = (layer, target, tile)
                if group_key not in groups:
                    groups[group_key] = {**issue, "layer": layer, "target": target, "tile": tile,
                                         "positions": [], "map_key": context.get("map_key")}
                groups[group_key]["positions"].append((index % parsed["w"], index // parsed["w"]))
    return list(groups.values())


def summary(groups):
    counts = Counter()
    for group in groups:
        counts[group["category"]] += len(group["positions"])
    return (f"Review: {counts['gap'] + counts['missing']} gap candidates · "
            f"{counts['warning']} warnings · {counts['animation']} animation candidates · "
            f"{counts['android']} Android-derived · {counts['unverified']} unverified cells")


def open_review(view):
    view.ensure_rendered()
    groups = list(view._gap_groups)
    win = tk.Toplevel(view)
    win.title("Used-tile gap review")
    win.geometry("1050x550")
    win.minsize(780, 420)
    ttk.Label(win, text=summary(groups), wraplength=1000).pack(fill="x", padx=12, pady=8)
    ttk.Label(win, text="Magenta: gap candidate · Yellow: warning · Cyan: animation candidate · Orange: Android-derived. "
              "Transparent-on-both cells are excluded. Listed coordinates refer to the selected layer.",
              wraplength=1000).pack(fill="x", padx=12, pady=(0, 8))
    bottom = ttk.Frame(win)
    bottom.pack(side="bottom", fill="x", padx=12, pady=10)
    holder = ttk.Frame(win)
    holder.pack(fill="both", expand=True, padx=12)
    columns = ("status", "layer", "target", "tile", "count", "reason")
    tree = ttk.Treeview(holder, columns=columns, show="headings", selectmode="browse")
    for name, label, width in zip(columns, ("Status", "Layer", "Sheet", "Tile", "Cells", "Reason"), (100, 50, 100, 50, 55, 580)):
        tree.heading(name, text=label)
        tree.column(name, width=width, minwidth=40, stretch=name == "reason")
    scroll = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    for i, group in enumerate(groups):
        mc, var = group["target"]
        tree.insert("", "end", iid=str(i), values=(group["category"], group["layer"], f"mc{mc}_{var}",
                    group["tile"], len(group["positions"]), group["reason"]))
    offsets = Counter()
    note = ttk.Label(bottom, text="Select a row, then inspect its first or next occurrence.")
    note.pack(side="left", padx=10)
    def inspect():
        selected = tree.selection()
        if not selected:
            return
        group = groups[int(selected[0])]
        if group["map_key"] != view.selected_key() or group not in view._gap_groups:
            note.configure(text="Map or layers changed. Reopen the review list.")
            return
        ordinal = offsets[selected[0]] % len(group["positions"])
        col, row = group["positions"][ordinal]
        offsets[selected[0]] += 1
        view.coordinator.inspector.inspect(view, col, row, group["layer"])
        image = view.viewer._img
        side = view._render_context.get("tile_size", 32)
        if image:
            canvas = view.viewer.canvas
            zoom = max(1, int(view.viewer._zoom))
            canvas.xview_moveto(max(0, (col * side * zoom - canvas.winfo_width()/2) / (image.width * zoom)))
            canvas.yview_moveto(max(0, (row * side * zoom - canvas.winfo_height()/2) / (image.height * zoom)))
        note.configure(text=f"Layer {group['layer']} · ({col}, {row}) · occurrence {ordinal+1}/{len(group['positions'])}")
    ttk.Button(bottom, text="Inspect / next occurrence", command=inspect).pack(side="right")
    tree.bind("<Double-1>", lambda _event: inspect())
    return win
