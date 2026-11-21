"""Inventory retained Mobile art in an OBB against surviving SPs; export evidence.

Local game data only. Exact pixel comparisons establish absence from the supplied
SP corpus, not which missing chapter used an image or whether retail ever draws it.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw
from ffd.containers.obb import load_obb_as_dict
from ffd.containers import parse_sp
from ffd.mobile.images import (iter_entries, entry_image, bip_groups,
                               battle_background_ids, battle_background, variant_count)
from ffd.images.ic import find_ic_offsets, parse_ic, render_ic


def digest(image):
    return hashlib.sha256(str(image.size).encode()+image.convert("RGBA").tobytes()).hexdigest()


def picture_packs(files):
    out = {k: files[k] for k in ("bg.dat", "feimg.dat", "chpk.dat", "ene.dat", "img_etc.dat") if k in files}
    if "bip.dat" in files:
        out.update({f"bip.dat#{i}": p for i, p in enumerate(bip_groups(files["bip.dat"]))})
    return out


def pictures(files):
    for pack, data in picture_packs(files).items():
        for entry, n, kind in iter_entries(data):
            for pal in range(n):
                image = entry_image(data, entry, pal)
                if image is not None:
                    yield pack, entry, pal, kind, image


def contact(images, path, columns=5, cell=(250, 220)):
    if not images:
        return
    out = Image.new("RGB", (columns*cell[0], ((len(images)+columns-1)//columns)*cell[1]), "#24242c")
    draw = ImageDraw.Draw(out)
    for i, (label, im) in enumerate(images):
        x, y = (i % columns)*cell[0], (i//columns)*cell[1]
        # Evidence uses integer nearest-neighbour magnification only.
        k = max(1, min((cell[0]-8)//im.width, (cell[1]-26)//im.height))
        art = im.convert("RGBA").resize((im.width*k, im.height*k), Image.Resampling.NEAREST)
        out.paste(art, (x+4, y+22), art)
        draw.text((x+4, y+3), label, fill="white")
    out.save(path)


def reverse_probe(raw):
    """Test seven known Android char atlases at their actual animation rectangles.

    Nonuniform 2x2 blocks rule out simply undoing an exact 2x upscale *at this
    sampling alignment*. They do not rule out approximate or manually drawn reconstructions.
    """
    from ffd.ports.android import AndroidBase
    from ffd.animation.parser import parse_field_anm, parse_btl_anm
    base = AndroidBase(raw)
    field = parse_field_anm(raw["field_anm.dat"])[1]
    battle = next(x for x in parse_btl_anm(raw["btlanm_sp.dat"])
                  if x["btl_entry"] == 0 and x["btl_sub"] == 1)
    rows = []
    for stem, anim in [("fldchr13_0", field), ("fldchr17_0", field)] + [
            (f"fldchr{model}_{pal}", battle) for model, pal in ((30, 0), (30, 4), (43, 0), (43, 4), (46, 0))]:
        im = base.original_image(stem)
        if im is None:
            continue
        total = bad = 0
        for frame in anim["frames"]:
            x, y, w, h = (frame[k] for k in ("x", "y", "w", "h"))
            if w % 2 or h % 2:
                continue
            crop = im.crop((x, y, x+w, y+h)).convert("RGBA")
            px = [p if p[3] else (0, 0, 0, 0) for p in crop.getdata()]
            for by in range(0, h, 2):
                for bx in range(0, w, 2):
                    block = [px[(by+dy)*w+bx+dx] for dy in (0, 1) for dx in (0, 1)]
                    if not any(p[3] for p in block):
                        continue
                    total += 1
                    bad += int(any(p != block[0] for p in block))
        rows.append({"stem": stem, "nontransparent_2x2_blocks": total,
                     "nonuniform_blocks": bad, "exact_nearest_2x": bad == 0})
    return rows


def character_examples(raw, slots, out):
    """Three separate, reproducible example overlays; no input files are changed."""
    from ffd.ports.android import AndroidBase
    from ffd.ports.sources import MobileSources
    from ffd.ports.character_recolor import indexed_sheet, suggest_mapping, sheet_fingerprint, apply_mapping
    from ffd.ports.model import PortItem, PortSet, save_portset
    from ffd.ports.build import plan, write_ffseraph
    label = "ChapterGladiatorHall"
    if label not in slots:
        return []
    sources, base = MobileSources(slots), AndroidBase(raw)
    examples = [("sol_nacht_colors", 13, 0, "fldchr13_0", (17, 0)),
                ("native_dark_knight_slot0", 43, 0, "fldchr43_0", None),
                ("native_knight_slot4", 46, 4, "fldchr46_4", None)]
    rows, previews = [], []
    for name, entry, palette, target, donor_ref in examples:
        source = {"slot": label, "pack": "chpk.dat", "entry": entry, "palette": palette}
        im = indexed_sheet(sources, source)
        options = {"spec": "auto", "menu_sheet": True}
        if donor_ref is not None:
            donor = indexed_sheet(sources, dict(source, entry=donor_ref[0], palette=donor_ref[1]))
            colors = suggest_mapping(im, donor)
            options["recolor"] = {"version": 1, "source_sha256": sheet_fingerprint(im), "colors": colors,
                                  "donor": {"entry": donor_ref[0], "palette": donor_ref[1]}, "suggestion": "index"}
            previews.append(("Sol with Nacht colors (inferred)", apply_mapping(im, colors)))
        else:
            previews.append(("Stored Dark Knight slot 0" if entry == 43 else "Stored Paladin slot 4", im))
        model, output_palette = map(int, target[6:].split("_"))
        item = PortItem("character", source, {"mode": "replace", "stem": target,
                        "id": model, "variant": output_palette}, options,
                        note="Custom suggestion" if donor_ref else "Stored Mobile palette; no inferred recoloring")
        ps = PortSet(items=[item], name=name)
        p = plan(ps, sources, base, strict=True)
        dest = out / "examples" / name
        result = write_ffseraph(p, dest)
        save_portset(ps, str(dest / "recipe.json"))
        rows.append({"name": name, "source": source, "target": target,
                     "palette_status": "custom index-transfer suggestion" if donor_ref else "stored native Mobile palette",
                     "written": result["written"], "warnings": p.warnings})
    contact(previews, out / "character_examples.png", columns=3, cell=(350, 330))
    (out / "character_examples.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return rows


def audit(obb, sp_dir, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    raw = load_obb_as_dict(obb, mode="raw")
    slots = {p.stem: parse_sp(p) for p in sorted(Path(sp_dir).glob("*.sp"))}
    report = {"obb": str(Path(obb).resolve()), "obb_sha256": hashlib.sha256(Path(obb).read_bytes()).hexdigest(),
              "obb_entries": len(raw), "scratchpads": [], "retained_pictures": [], "backgrounds": [],
              "embedded_ic_candidates": [], "errors": []}
    known, chars, char_variants = {}, {}, {}
    for label, files in slots.items():
        counts, shapes = Counter(), Counter()
        for pack, entry, pal, kind, image in pictures(files):
            known.setdefault(digest(image), []).append([label, pack, entry, pal])
            counts[pack] += 1
            if pack == "chpk.dat":
                shapes[str(image.size)] += 1
                chars.setdefault(digest(image), []).append([label, entry, pal])
                char_variants.setdefault(entry, set()).add(pal)
        report["scratchpads"].append({"slot": label, "file_count": len(files), "pictures": dict(counts),
                                       "sp_sha256": hashlib.sha256((Path(sp_dir)/(label+".sp")).read_bytes()).hexdigest(),
                                       "character_shapes": dict(shapes)})
    report["unique_sp_character_images"] = len(chars)
    report["character_entry_palette_coverage"] = {str(k): sorted(v) for k,v in sorted(char_variants.items())}
    from ffd.jobs.parser import parse_jobs_mobile, parse_jobs_android
    android_jobs = {j["id"]: j.get("body", b"") for j in parse_jobs_android(raw["boot_data.dat"]) if j}
    from ffd.text.system_message import parse_system_message_msd
    english_jobs = parse_system_message_msd(raw["system_message.dat"]).get("Job", [])
    report["native_job_palette_coverage"] = []
    for slot, files in slots.items():
        for job in parse_jobs_mobile(files.get("boot_data.dat", b"")):
            if not job:
                continue
            mb, ab = job.get("body", b""), android_jobs.get(job["id"], b"")
            for variant, k in enumerate((1, 3)):
                if len(mb) <= k or len(ab) <= k or not mb[k]:
                    continue
                n = variant_count(files["chpk.dat"], mb[k])
                if not n:
                    continue
                report["native_job_palette_coverage"].append({
                    "slot": slot, "job_id": job["id"], "job_name": job.get("name"),
                    "android_english_job_name": english_jobs[job["id"]].get("en") if job["id"] < len(english_jobs) else None,
                    "body_variant": variant, "mobile_entry": mb[k], "native_palettes": list(range(n)),
                    "android_model": ab[k], "existing_android_palettes": [p for p in range(n)
                    if f"fldchr{ab[k]}_{p}.dat" in raw or f"fldchr{ab[k]}_{p}.png" in raw]})
    extras = []
    for pack, entry, pal, kind, image in pictures(raw):
        h = digest(image)
        matches = known.get(h, [])
        row = {"pack": pack, "entry": entry, "palette": pal, "kind": kind,
               "size": image.size, "rgba_sha256": h, "exact_sp_matches": matches}
        if not matches:
            name = f"{pack.replace('.dat','').replace('#','_')}_{entry}_p{pal}.png"
            (out / "obb_only").mkdir(exist_ok=True)
            image.save(out / "obb_only" / name)
            row["export"] = "obb_only/" + name
            if len(extras) < 100:
                extras.append((f"{pack} #{entry} p{pal}", image))
        report["retained_pictures"].append(row)
    known_bg = {}
    for label, files in slots.items():
        for entry, n in battle_background_ids(files):
            for pal in range(n):
                im = battle_background(files, entry, pal)
                if im is not None:
                    known_bg.setdefault(digest(im), []).append([label, entry, pal])
    backgrounds = []
    for entry, n in battle_background_ids(raw):
        for pal in range(n):
            im = battle_background(raw, entry, pal)
            if im is None:
                continue
            matches = known_bg.get(digest(im), [])
            report["backgrounds"].append({"entry": entry, "palette": pal, "exact_sp_matches": matches})
            if not matches:
                (out / "backgrounds").mkdir(exist_ok=True)
                im.save(out / "backgrounds" / f"bg{entry}_p{pal}_frame0.png")
                backgrounds.append((f"background {entry} p{pal}", im))
    # Bounded signature scan: all decoded OBB entries, including PNG/OGG payloads.
    # A valid candidate needs a complete palette, tile table and referenced tile data.
    for name, data in raw.items():
        for off in find_ic_offsets(data):
            try:
                ic = parse_ic(data, off)
                if ic is None or not ic.tile_table:
                    continue
                end = ic.tile_data_start+(max(t[0] for t in ic.tile_table)+1)*ic.tile_bytes
                if end > len(data):
                    continue
                im = render_ic(ic)
                row = {"file": name, "offset": off, "end": end, "size": im.size,
                       "rgba_sha256": digest(im), "exact_sp_matches": known.get(digest(im), []),
                       "status": "candidate; signature alone does not prove Mobile provenance"}
                report["embedded_ic_candidates"].append(row)
                if name not in ("bg.dat", "bip.dat", "feimg.dat"):
                    (out / "candidates").mkdir(exist_ok=True)
                    im.save(out / "candidates" / f"{Path(name).stem}_{off}.png")
            except (ValueError, IndexError, OSError) as exc:
                report["errors"].append({"file": name, "offset": off, "error": str(exc)})
    report["summary"] = {"retained_picture_variants": len(report["retained_pictures"]),
                          "obb_only_picture_variants": sum(not r["exact_sp_matches"] for r in report["retained_pictures"]),
                          "background_variants": len(report["backgrounds"]),
                          "obb_only_background_variants_frame0": len(backgrounds),
                          "signature_candidates": len(report["embedded_ic_candidates"])}
    contact(backgrounds, out / "obb_only_backgrounds.png")
    contact(extras, out / "obb_only_pictures.png", cell=(260, 290))
    report["android_reverse_probe"] = reverse_probe(raw)
    (out / "android_reverse_probe.json").write_text(json.dumps(report["android_reverse_probe"], indent=2), encoding="utf-8")
    report["character_examples"] = character_examples(raw, slots, out)
    (out / "audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--obb", required=True)
    p.add_argument("--sp-dir", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    result = audit(a.obb, a.sp_dir, a.out)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
