"""Visual evidence for the local fldchr154_1 conversion draft."""
import json
from pathlib import Path

from PIL import Image

from ..gui_stub import ImageTk, messagebox, tk, ttk
from . import remaster as R

TARGET = "fldchr154_1"
REFERENCE_PATH = "Postgame/154_01.png"
DRAFT = R.LOCAL / "drafts" / f"{TARGET}.review-draft.json"
CHOICES = ("Confirm", "Needs changes")


def load_evidence(report, row, draft_path=DRAFT):
    raw = draft_path.read_bytes()
    draft = json.loads(raw)
    if (draft["schema"] != "fforacle.character-conversion-review-draft/1"
            or draft["target"] != TARGET or row["target"] != TARGET
            or draft["reference"]["path"] != row["path"] or row["path"] != REFERENCE_PATH
            or draft["reference"]["sha256"] != row["sha256"]
            or draft["reference"]["review_revision"] != row["revision"]
            or draft["android_target"]["sha256"] != row["android_sha256"]
            or draft["catalog_sha256"] != report["catalog_sha256"]):
        raise ValueError("The draft and selected sheet have different evidence.")
    R.validate(report, row, R.CATALOG)
    if R.review_state(row) != "accept-reference" or row["protected"]:
        raise ValueError("The local draft requires an accepted reference and an unprotected target.")
    reference, android = R.inspect_pair(report, row)
    source = draft["proposed_source"]
    files, sha, _ = R.load_source(Path(report["scratchpads"]) / source["slot"], "mobile")
    if sha != source["sha256"]:
        raise ValueError("The Mobile donor changed.")
    donor = R.entry_image(files["chpk.dat"], source["entry"], source["palette"], indexed=True)
    spec_bytes = (R.ROOT / draft["geometry"]["sibling_spec"]).read_bytes()
    if R.digest(spec_bytes) != draft["geometry"]["sibling_spec_sha256"]:
        raise ValueError("The approved sibling mapping changed.")
    spec = json.loads(spec_bytes)
    frames = spec["extra_frames"]
    layouts = R.NativeLayouts("mobile", files, lambda *_: None)
    record = layouts.record(source["member"], source["field_record"])
    if (donor is None or donor.mode != "P" or donor.size != reference.size or android is None
            or record is None or len(frames) != 3
            or [tuple(frame["mobile_rect"]) + (0,) for frame in frames] != record.sprites):
        raise ValueError("The current donor or pose rectangles differ from the draft.")

    rgba = donor.convert("RGBA")
    colors = {}
    for index, before, after in zip(donor.getdata(), rgba.getdata(), reference.getdata()):
        if before[3] != after[3]:
            raise ValueError("The palette comparison requires identical alpha.")
        if before[3]:
            pair = (before[:3], after[:3])
            if colors.setdefault(index, pair) != pair:
                raise ValueError("A source index has multiple reference colors.")

    poses = []
    for frame in frames:
        images = []
        for image, key in ((rgba, "mobile_rect"), (reference, "mobile_rect"), (android, "android_rect")):
            x, y, w, h = frame[key]
            if not (0 <= x < x+w <= image.width and 0 <= y < y+h <= image.height):
                raise ValueError("A proposed crop falls outside its sheet.")
            images.append(image.crop((x, y, x+w, y+h)))
        poses.append(images)
    return R.digest(raw), poses, sorted(colors.items())


def receipt_path(draft_path, draft_sha):
    return draft_path.with_name(f"{TARGET}.{draft_sha}.visual-review.json")


def save_visual_review(report, row, draft_sha, reviewer, palette, pose_order, draft_path=DRAFT):
    reviewer = reviewer.strip()
    if not reviewer or palette not in CHOICES or pose_order not in CHOICES:
        raise ValueError("Choose both decisions and enter your name.")
    if load_evidence(report, row, draft_path)[0] != draft_sha:
        raise ValueError("The draft changed. Reopen this review.")
    receipt = receipt_path(draft_path, draft_sha)
    with receipt.open("x", encoding="utf-8") as file:
        json.dump(dict(target=TARGET, draft_sha256=draft_sha, reviewer=reviewer,
                       palette=palette, pose_order=pose_order), file, indent=2)
    return receipt


def open_variant_review(parent, report, row):
    try:
        evidence = load_evidence(report, row)
    except (OSError, ValueError, KeyError) as exc:
        messagebox.showerror("Variant draft", str(exc), parent=parent)
        return
    window = tk.Toplevel(parent)
    window.title(f"{TARGET} · palette and pose order")
    window.transient(parent)
    digest, poses, colors = evidence
    ttk.Label(window, text="Rows show the proposed pose order from the approved variant 0 mapping.\n"
              "The checked Android records contain no direct field owner for variant 1.",
              padding=8).pack(anchor="w")

    controls = ttk.Frame(window, padding=(8, 0))
    controls.pack(anchor="w")
    ttk.Label(controls, text="Zoom").pack(side="left", padx=(0, 4))
    zoom = ttk.Combobox(controls, state="readonly", values=("1×", "2×", "3×"), width=4)
    zoom.current(0)
    zoom.pack(side="left")
    ttk.Label(controls, text="Mobile and reference start at 2× to align with Android.").pack(side="left", padx=8)
    grid = ttk.Frame(window, padding=8)
    grid.pack(fill="x")
    for column, title in enumerate(("Mobile donor · palette 0", "Accepted reference", "Android variant 1")):
        ttk.Label(grid, text=title).grid(row=0, column=column + 1, padx=8)
    labels = []
    for number, images in enumerate(poses, 1):
        position = ("Left", "Middle", "Right")[number - 1]
        ttk.Label(grid, text=f"{number} · {position}").grid(row=number, column=0, sticky="w")
        for column, image in enumerate(images, 1):
            label = ttk.Label(grid)
            label.grid(row=number, column=column, padx=8, pady=3)
            labels.append((label, image, 2 if column < 3 else 1))

    def render(*_):
        for label, image, base_scale in labels:
            scale = base_scale * (zoom.current() + 1)
            preview = image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
            label.photo = ImageTk.PhotoImage(preview, master=window)
            label.configure(image=label.photo)

    zoom.bind("<<ComboboxSelected>>", render)
    render()
    palette = ttk.LabelFrame(window, text="Visible palette indices · donor → accepted reference", padding=8)
    palette.pack(fill="x", padx=8)
    for position, (index, (before, after)) in enumerate(colors):
        swatch = ttk.Frame(palette)
        swatch.grid(row=position // 4, column=position % 4, sticky="w", padx=4)
        ttk.Label(swatch, text=str(index), width=3).pack(side="left")
        for color in (before, after):
            hex_color = "#%02x%02x%02x" % color
            tk.Label(swatch, text=hex_color, background=hex_color,
                     foreground="black" if sum(color) > 400 else "white").pack(side="left")

    form = ttk.Frame(window, padding=8)
    form.pack(fill="x")
    choices = {}
    for column, label in enumerate(("Palette", "Pose order")):
        ttk.Label(form, text=label).grid(row=0, column=column)
        choices[label] = ttk.Combobox(form, state="readonly", values=CHOICES, width=15)
        choices[label].grid(row=1, column=column, padx=4)
    ttk.Label(form, text="Reviewer").grid(row=0, column=2)
    reviewer = ttk.Entry(form, width=15)
    reviewer.grid(row=1, column=2, padx=4)
    receipt = receipt_path(DRAFT, digest)
    status = tk.StringVar(window, "Visual decisions only. FFSeraph validation requires separate approval.")
    if receipt.is_file():
        try:
            saved = json.loads(receipt.read_text(encoding="utf-8"))
            status.set(f"Saved by {saved['reviewer']} · palette {saved['palette']} · pose order {saved['pose_order']}")
        except (OSError, ValueError, KeyError) as exc:
            status.set(f"Cannot read the saved visual review. {exc}")

    def save():
        palette_choice, pose_choice = (picker.get() for picker in choices.values())
        try:
            save_visual_review(report, row, digest, reviewer.get(), palette_choice, pose_choice)
        except (OSError, ValueError, KeyError) as exc:
            status.set(str(exc))
            return
        status.set("Visual decisions saved. FFSeraph validation requires separate approval.")
        button.state(["disabled"])

    button = ttk.Button(form, text="Save visual review", command=save)
    button.grid(row=1, column=3, padx=4)
    if receipt.is_file():
        button.state(["disabled"])
    ttk.Label(window, textvariable=status, wraplength=670, padding=8).pack(anchor="w")
    return window
