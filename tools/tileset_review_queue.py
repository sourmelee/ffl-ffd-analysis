#!/usr/bin/env python3
"""Build a local visual review queue from disabled tileset recipes."""

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.maps.tileset_review_queue import ChipAnimations, excerpt_draws, indexed_maps, select_excerpts
from ffd.ports.android import AndroidBase
from ffd.ports.approved import REVIEW_CATALOG, approved_catalog, bind_source
from ffd.ports.convert import convert_item
from ffd.ports.model import load_portset, target_stem
from ffd.ports.sources import MobileSources
from ffd.tilesets.provenance import TileProvenance
from ffd.tilesets.reconstruction import fingerprint
from tools.tileset_conversion_audit import capture_android_maps, cell_coverage

TEMPLATE = Path(__file__).with_suffix("")
OUT = ROOT / "local/tileset_review_queue"


def atomic_write(path, write):
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
        temp = Path(handle.name)
    try:
        write(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Atlases:
    def __init__(self, base, out):
        self.base = base
        self.folder = out / "atlases"
        self.folder.mkdir(parents=True, exist_ok=True)

    def save(self, image):
        name = f"{fingerprint(image)}.png"
        path = self.folder / name
        if not path.is_file():
            atomic_write(path, lambda temp: image.save(temp, format="PNG", compress_level=2))
        return f"atlases/{name}"

    @lru_cache(maxsize=256)
    def original(self, stem):
        image = self.base.original_image(stem)
        return self.save(image) if image is not None and image.size == (512, 512) else None


def recipe_evidence(item):
    evidence = item.to_json()
    if path := evidence["options"].get("tileset_layout"):
        layout = Path(path)
        evidence["options"]["tileset_layout"] = hashlib.sha256(layout.read_bytes()).hexdigest()
    return evidence


def build_queue(base, sources, context, out):
    catalog = load_portset(REVIEW_CATALOG)
    approved = {target_stem(i) for i in approved_catalog().items if i.kind == "tileset" and i.enabled}
    targets = [target_stem(i) for i in catalog.items]
    if (len(set(targets)) != len(targets) or approved.intersection(targets)
            or any(i.kind != "tileset" or i.enabled or i.target.get("mode") != "replace" for i in catalog.items)):
        raise ValueError("The review catalog must contain only unique disabled, unapproved tileset replacements.")
    records = capture_android_maps(base.proper)
    maps = indexed_maps(records.map_data.values())
    animation = ChipAnimations(base.proper.get("capk.dat"), base.proper.get("field_constant.dat", b""))
    atlases = Atlases(base, out)
    rows = []
    for default, stem in zip(catalog.items, targets, strict=True):
        row = {"id": default.id, "target": stem, "note": default.note, "source": default.source}
        try:
            row.update(build_entry(default, stem, base, sources, context, atlases, maps, animation))
        except (ValueError, KeyError, LookupError, OSError) as exc:
            row["error"] = str(exc)
        rows.append(row)
    return {"schema": 1, "map_count": len(records.map_data), "warnings": len(records.warnings), "rows": rows}


def build_entry(default, stem, base, sources, context, atlases, maps, animation):
    original = base.original_image(stem)
    if original is None:
        raise ValueError("The Android reference sheet is unavailable.")
    item = bind_source(default, sources, context)
    item.options["fill_from_android"] = False
    trace = TileProvenance()
    draft = convert_item(item, sources, base, context, encode_files=False, tile_trace=trace).image
    coverage = cell_coverage(original, draft)
    fallback = set(coverage["missing_mobile_cells"])
    retained = {y * 16 + x for (x, y), cell in trace.cells.items()
                if any(step["source"].get("platform") == "android" for step in cell["contributors"])}
    selections, usage = select_excerpts(maps.get(stem, ()), stem, fallback, retained, animation)
    views = [{"map": record.id, "map_sha256": record.raw_sha256, "rect": rect,
              "focus": focus, "draws": excerpt_draws(record, rect, stem, animation, atlases.original)}
             for record, rect, focus in selections]
    evidence = {"original": atlases.original(stem), "draft": atlases.save(draft),
                "fallback": sorted(fallback), "retained": sorted(retained), "contexts": views, "usage": usage}
    identity = {"schema": 1, "recipe": recipe_evidence(default), "evidence": evidence}
    revision = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(evidence, revision=revision)


def html(payload):
    def read(name):
        return (TEMPLATE / name).read_text(encoding="utf-8")

    # Keep data in a script element so the gallery can be opened as a local file.
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    markup = read("page.html").replace("/* STYLES */", read("page.css")).replace("/* SCRIPT */", read("page.js"))
    return markup.replace("{{REVIEW_DATA}}", data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sp", type=Path, nargs="+", required=True, help="Original Mobile scratchpads")
    parser.add_argument("--proper", type=Path, required=True, help="Decoded Android assets and map records")
    parser.add_argument("--raw", type=Path, help="Optional matching raw Android extraction")
    parser.add_argument("--out", type=Path, default=OUT, help="Local output directory")
    args = parser.parse_args(argv)
    paths = {path.stem: str(path) for path in args.sp}
    if len(paths) != len(args.sp):
        parser.error("Use a single scratchpad for each chapter.")
    args.out.mkdir(parents=True, exist_ok=True)
    payload = build_queue(AndroidBase.from_folders(args.raw, args.proper), MobileSources.from_paths(paths),
                          {"sp_paths": paths}, args.out)
    path = args.out / "index.html"
    atomic_write(path, lambda temp: temp.write_text(html(payload), encoding="utf-8"))
    rows = payload["rows"]
    print(f"{len(rows)} recipes, {sum('draft' in row for row in rows)} previews, "
          f"{sum(bool(row.get('contexts')) for row in rows)} with map excerpts, "
          f"{sum(bool(row.get('usage', {}).get('animated')) for row in rows)} with animated placements")
    print(path)


if __name__ == "__main__":
    main()
