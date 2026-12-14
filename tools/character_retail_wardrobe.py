#!/usr/bin/env python3
"""Build the Character Creator's retail reference wardrobe from the semantic component library.

Each Mobile component family (outfit of one job, or identity details of one
party member, per body cut) becomes one wardrobe item. Its cells hold the
original source pixels under the component masks, on the Mobile 7 x 2 battle
grid, which has the Creator's 16 x 24 battle cell size. Every distinct source
sheet rendering becomes a selectable variant.

The output stays local (default ``local/character_retail_wardrobe.json``) and
carries the ``retail`` namespace: the Creator lists it as a separate wardrobe
and refuses to save or export characters that wear retail items. Components are
unreviewed proposals, so every item is ``status: pending``.

Example, from ``Python/``::

    python tools/character_retail_wardrobe.py --library local/character_component_library.json \\
        --mobile ../Mobile/Scratchpads --android ../Android/proper_obb --out local/character_retail_wardrobe.json
"""
import argparse
import base64
import hashlib
import io
import json
from collections import OrderedDict, defaultdict
from pathlib import Path, PureWindowsPath
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.character_workshop.retail_wardrobe import GRIDS, NAMESPACE, SCHEMA, SOURCE, parse
from ffd.character_workshop.body_project import CELL

BATTLE = (GRIDS["battle"][0] * CELL[0], GRIDS["battle"][1] * CELL[1])


def _stem(path):
    return PureWindowsPath(path).stem if "\\" in str(path) else Path(path).stem


def _png(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


def _names(android_dir):
    jobs, members = {}, {}
    try:
        from ffd.constants import CHARA_TABLE
        members = {int(row[0]): str(row[2]) for row in CHARA_TABLE if row and str(row[2]).strip()}
    except Exception:
        pass
    if android_dir:
        msd = Path(android_dir) / "system_message.msd"
        if msd.is_file():
            try:
                from ffd.text.system_message import parse_system_message_msd
                tables = parse_system_message_msd(msd.read_bytes())
                jobs = {i: row.get("en", "") for i, row in enumerate(tables.get("Job", [])) if row.get("en")}
            except Exception:
                pass
    return jobs, members


def build(library, mobile_dir, android_dir=None, max_variants=6):
    from ffd.ports.sources import MobileSources
    from ffd.ports.session import slot_label
    sp = {p.stem: str(p) for p in sorted(Path(mobile_dir).glob("*.sp"))}
    sources = MobileSources.from_paths({slot_label(k): v for k, v in sp.items()}, None)
    label_of = {k: slot_label(k) for k in sp}
    jobs, members = _names(android_dir)
    refs = library["references"]
    groups = defaultdict(list)
    for comp in library["components"]:
        fam = comp["family"]
        if fam["platform"] != "mobile" or fam["role"] not in ("outfit", "identity") or comp.get("native_size") != list(CELL):
            continue
        groups[(fam["role"], int(fam["owner"]), int(fam.get("cut", 0)))].append(comp)
    sheets, items, skipped = {}, [], defaultdict(int)
    for (role, owner, cut), comps in sorted(groups.items()):
        # source sheet -> cell index -> union mask
        per_source = defaultdict(lambda: defaultdict(set))
        for comp in comps:
            runs = comp["mask"]["mask_runs"]
            for occ in comp["occurrences"]:
                ref = refs.get(occ["reference"])
                if not ref or ref["source"].get("platform") != "mobile":
                    continue
                x0, y0, x1, y1 = ref["frame_rect"]
                if (x1 - x0, y1 - y0) != CELL:
                    skipped["frame size"] += 1
                    continue
                src = ref["source"]
                key = (_stem(src["source"]), int(src["entry"]), int(src["palette"]))
                index = (y0 // CELL[1]) * GRIDS["battle"][0] + x0 // CELL[0]
                for y, x, n in runs:
                    per_source[key][(index, x0, y0)].update((y, x + i) for i in range(n))
        variants, seen = [], set()
        for (stem, entry, palette), cells in sorted(per_source.items(), key=lambda kv: -len(kv[1])):
            if stem not in label_of:
                skipped["missing scratchpad"] += 1
                continue
            sk = (stem, entry, palette)
            if sk not in sheets:
                image = sources.image(label_of[stem], "chpk.dat", entry, palette)
                sheets[sk] = image.convert("RGBA") if image is not None else None
            sheet = sheets[sk]
            if sheet is None or sheet.size != BATTLE:
                skipped["not a 112x48 battle sheet"] += 1
                continue
            rendered = {}
            for (index, x0, y0), pixels in sorted(cells.items()):
                frame = sheet.crop((x0, y0, x0 + CELL[0], y0 + CELL[1]))
                out = Image.new("RGBA", CELL)
                for y, x in pixels:
                    if 0 <= x < CELL[0] and 0 <= y < CELL[1]:
                        out.putpixel((x, y), frame.getpixel((x, y)))
                if out.getbbox():
                    rendered[str(index)] = out
            if not rendered:
                continue
            fingerprint = hashlib.sha256(b"".join(rendered[i].tobytes() for i in sorted(rendered, key=int))).hexdigest()
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            variants.append({"name": f"{stem} chpk {entry} palette {palette}",
                             "source": {"scratchpad": stem, "pack": "chpk.dat", "entry": entry, "palette": palette,
                                        "sheet_sha256": hashlib.sha256(sheet.tobytes()).hexdigest()},
                             "cells": {"battle": {i: _png(img) for i, img in rendered.items()}}})
            if len(variants) >= max_variants:
                break
        if not variants:
            continue
        who = (jobs.get(owner) or f"Job {owner}") if role == "outfit" else (members.get(owner) or f"Member {owner}")
        name = f"{who} {'outfit' if role == 'outfit' else 'identity details'}" + (f" (cut {cut})" if cut else "")
        items.append({"key": f"retail:{role}:{owner}:{cut}", "role": role, "owner": owner, "cut": cut, "name": name,
                      "outfit": f"Retail · {who}", "status": "pending",
                      "components": sorted(c["id"] for c in comps), "variants": variants})
    doc = OrderedDict(schema=SCHEMA, namespace=NAMESPACE, source=SOURCE,
                      generated_from={"library_schema": library.get("schema"), "components": sum(len(v) for v in groups.values())},
                      note="Original Mobile pixels under unreviewed component masks. Reference only: the Creator will not save or export characters wearing these items.",
                      items=items)
    parse(doc)
    return doc, dict(skipped)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--library", type=Path, default=ROOT / "local/character_component_library.json")
    parser.add_argument("--mobile", type=Path, required=True, help="folder with the Mobile .sp scratchpads")
    parser.add_argument("--android", type=Path, help="Android proper_obb folder (for English job names)")
    parser.add_argument("--out", type=Path, default=ROOT / "local/character_retail_wardrobe.json")
    parser.add_argument("--max-variants", type=int, default=6)
    args = parser.parse_args(argv)
    library = json.loads(args.library.read_text(encoding="utf-8"))
    doc, skipped = build(library, args.mobile, args.android, args.max_variants)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    roles = defaultdict(int)
    for item in doc["items"]:
        roles[item["role"]] += 1
    print(f"{len(doc['items'])} items {dict(roles)}, {sum(len(i['variants']) for i in doc['items'])} variants; skipped {skipped}")
    print(args.out)


if __name__ == "__main__":
    main()
