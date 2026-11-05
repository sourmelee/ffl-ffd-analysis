"""Read-only review of the complete converted sheet, including unused cells."""
from ..gui_stub import tk, ttk
from ..maps.gap_review import classify_tile, animated_tiles, COLORS
from ..maps.cell_inspection import crop_tile


def review_sheet(original, replacement, trace, obb=None, mc_id=None):
    if replacement is None:
        return []
    animated = animated_tiles(obb or {}, mc_id) or set()
    columns = replacement.width // 32
    rows = []
    for row in range(replacement.height // 32):
        for col in range(columns):
            tile = row * columns + col
            details = trace.describe(col, row) if trace else None
            issue = classify_tile(crop_tile(original, tile, 32), crop_tile(replacement, tile, 32),
                                  details, animated=tile in animated)
            if issue:
                rows.append({**issue, "col": col, "row": row, "tile": tile})
    return rows


def draw_review(editor, replacement):
    rows = review_sheet(editor._tileset_android_orig_img, replacement, editor._tileset_preview_trace,
                        editor.data.obb_files or {}, editor._tileset_mc_id)
    editor._tileset_review_rows = rows
    canvas = editor._preview_canvas
    canvas.delete("tileset-gap-review")
    if getattr(editor, "_tileset_gap_highlight", None) is None or not editor._tileset_gap_highlight.get():
        return
    side = 32 * max(1, int(editor._zoom_preview.get() or 1))
    for issue in rows:
        if issue["category"] == "android":
            continue
        x, y = issue["col"] * side, issue["row"] * side
        canvas.create_rectangle(x+1, y+1, x+side-1, y+side-1,
            outline=COLORS.get(issue["category"], "#ffe14a"), width=2, tags="tileset-gap-review")


def open_sheet_review(editor):
    editor._draw_preview_tileset()
    rows = list(getattr(editor, "_tileset_review_rows", []))
    win = tk.Toplevel(editor)
    win.title("Tileset cell review")
    win.geometry("850x500")
    win.minsize(700, 360)
    ttk.Label(win, text="Complete sheet, including cells not used by the current map. "
              "Gap candidates are magenta; animation candidates cyan; warnings yellow. "
              "Android fill is listed separately. Transparency alone does not establish missing art.",
              wraplength=800).pack(fill="x", padx=12, pady=10)
    bottom = ttk.Frame(win)
    bottom.pack(side="bottom", fill="x", padx=12, pady=10)
    holder = ttk.Frame(win)
    holder.pack(fill="both", expand=True, padx=12)
    tree = ttk.Treeview(holder, columns=("cell", "status", "reason"), show="headings", selectmode="browse")
    for col, width in (("cell", 85), ("status", 100), ("reason", 610)):
        tree.heading(col, text=col.capitalize())
        tree.column(col, width=width, stretch=col == "reason")
    sb = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    for i, issue in enumerate(rows):
        tree.insert("", "end", iid=str(i), values=(f"{issue['col']},{issue['row']}", issue["category"], issue["reason"]))
    note = ttk.Label(bottom, text=f"{len(rows)} cells to review")
    note.pack(side="left")
    key = editor._spec.get("_settings_key")
    def locate():
        if editor._spec.get("_settings_key") != key or rows != getattr(editor, "_tileset_review_rows", []):
            note.configure(text="Tileset changed; reopen this review.")
            return
        if not tree.selection():
            return
        issue = rows[int(tree.selection()[0])]
        canvas = editor._preview_canvas
        side = 32 * max(1, int(editor._zoom_preview.get() or 1))
        image = editor._tileset_preview_trace.output
        if image is None:
            return
        canvas.delete("tileset-review-selection")
        x, y = issue["col"] * side, issue["row"] * side
        canvas.create_rectangle(x, y, x+side, y+side, outline="#ffe14a", width=3, tags="tileset-review-selection")
        canvas.xview_moveto(max(0, (x-canvas.winfo_width()/2) / (image.width * side / 32)))
        canvas.yview_moveto(max(0, (y-canvas.winfo_height()/2) / (image.height * side / 32)))
        note.configure(text=f"Cell ({issue['col']}, {issue['row']}) · {issue['reason']}")
    ttk.Button(bottom, text="Locate in preview", command=locate).pack(side="right")
    tree.bind("<Double-1>", lambda _event: locate())
    return win
