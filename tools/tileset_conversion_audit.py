"""Audit approved tileset outputs without silently hiding Android backfill.

Reads separately supplied game files. The JSON report contains metadata/hashes;
optional PNG previews contain original artwork and belong in local output only.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from ffd.containers import parse_sp
from ffd.ports.android import AndroidBase, FolderFiles, decode_container, decode_icp_engine
from ffd.ports.approved import approved_catalog, bind_source
from ffd.ports.convert import _clean_transparent, convert_item
from ffd.ports.model import PortSet, save_portset, target_stem
from ffd.ports.session import slot_label
from ffd.ports.sources import MobileSources
from ffd.tilesets.geometry import RETAINED_ANDROID
from ffd.tilesets.provenance import TileProvenance
from ffd.tilesets.reconstruction import fingerprint


def cell_coverage(original, converted):
    """Inspect visibility separately from pixel/alpha differences in Mobile art."""
    if original.size != (512, 512) or converted.size != original.size:
        raise ValueError("Tileset audit requires matching 512x512 sheets")

    def cells(image):
        return np.array(image.convert("RGBA")).reshape(16, 32, 16, 32, 4).transpose(
            0, 2, 1, 3, 4).reshape(256, 32, 32, 4)

    old, new = cells(original), cells(converted)
    occupied = np.any(old[..., 3] > 0, axis=(1, 2))
    visible = np.any(new[..., 3] > 0, axis=(1, 2))
    same = np.all(old == new, axis=(1, 2, 3))
    alpha = np.any(old[..., 3] != new[..., 3], axis=(1, 2))
    return {
        "occupied_cells": int(occupied.sum()),
        "mobile_visible_cells": int((occupied & visible).sum()),
        "missing_mobile_cells": np.flatnonzero(occupied & ~visible).tolist(),
        "extra_visible_cells": np.flatnonzero(~occupied & visible).tolist(),
        "exact_android_cells": np.flatnonzero(occupied & same).tolist(),
        "different_alpha_cells": np.flatnonzero(occupied & visible & alpha).tolist(),
        "note": "Alpha/pixel differences alone do not prove a discrepancy; Mobile art is different.",
    }


def capture_android_maps(proper):
    from ffd.tileset_genealogy.map_context_sources import capture_android
    from ffd.tileset_genealogy.model import Corpus

    files = {name: proper[name] for name in proper
             if re.fullmatch(r"mpk(?:h\d+|\d+_\d+)\.dat", name) or name == "capk.dat"}
    corpus = Corpus()
    capture_android(corpus, files)
    return corpus


def indexed_map_usage(proper, *, corpus=None):
    """Count referenced destination cells and expand the Android chip frame runs."""
    from ffd.field.chips import ChipWorld, load_chip_attribute

    if corpus is None:
        corpus = capture_android_maps(proper)
    chip_data = proper.get("capk.dat")
    frame_cache = {}
    maps_by_target = defaultdict(set)
    references = defaultdict(lambda: defaultdict(set))
    for record in corpus.map_data.values():
        for slot, ref in record.slots.items():
            mc, variant = ref["mc_id"], ref["variant"]
            target = f"mc{mc}_{variant}"
            maps_by_target[target].add(record.id)
            if mc not in frame_cache:
                frames = {}
                if chip_data:
                    try:
                        world = ChipWorld(1, 1, [])
                        load_chip_attribute(world, chip_data, 0, mc)
                        for chip, attr in enumerate(world.records[0][:world.tinfo[0][3]]):
                            if attr[3] and attr[4] in (0, 1) and attr[5] > 0:
                                frames[chip] = tuple(range(chip, min(256, chip + attr[5])))
                    except (ValueError, IndexError, struct.error):
                        frames = None
                frame_cache[mc] = frames
            frames = frame_cache[mc] or {}
            used = set()
            for layer in record.layers:
                if layer is None:
                    continue
                words = np.asarray(layer)
                used.update(map(int, np.unique(words[(words != 0) & (words >> 8 == slot)] & 255)))
            for chip in used:
                for frame in frames.get(chip, (chip,)):
                    references[target][frame].add(record.id)
    return {
        "maps": len(corpus.map_data), "map_read_warnings": len(corpus.warnings),
        "chip_attributes_sha256": hashlib.sha256(chip_data).hexdigest() if chip_data else None,
        "missing_chip_records": sorted(mc for mc, frames in frame_cache.items() if frames is None),
        "references": {key: {"map_records": len(maps), "cells": {
            tile: sorted(maps) for tile, maps in sorted(references[key].items())}}
            for key, maps in sorted(maps_by_target.items())},
    }


def map_stack_evidence(android, mobile_slots, sources, base, targets):
    """Read every Android occurrence and same-ID, same-size Mobile candidate stack."""
    from ffd.tileset_genealogy.map_context_sources import capture_mobile
    from ffd.tileset_genealogy.model import Corpus
    from ffd.tilesets.recipe_materials import cell

    mobile = Corpus()
    for chapter, files in mobile_slots.items():
        capture_mobile(mobile, files, chapter)
    by_identity = defaultdict(list)
    for record in mobile.map_data.values():
        by_identity[record.map_id, record.width, record.height].append(record)

    crop_cache = {}

    def stack(record, index):
        layers = []
        for plane, words in enumerate(record.layers):
            if words is None:
                continue
            slot, tile = divmod(words[index], 256)
            ref = record.slots.get(slot)
            if ref is None:
                continue
            if record.platform == "android":
                identity = (ref["mc_id"], ref["variant"])
                sheet = f"mc%d_%d" % identity
                size = 32
            else:
                identity = (record.chapter, ref["entry"], ref["palette"])
                sheet = "%s/CPK%d/palette%d" % identity
                size = 16
            key = (sheet, tile)
            if key not in crop_cache:
                image = base.original_image(sheet) if size == 32 else sources.tileset(*identity)
                alpha = cell(image, tile, size).getchannel("A").getextrema() if image is not None else None
                crop_cache[key] = dict(zip(("min_alpha", "max_alpha"), alpha)) if alpha is not None else {}
            layers.append({"plane": plane, "sheet": sheet, "tile": tile,
                           "animated": (slot, tile) in record.animated, **crop_cache[key]})
        return layers

    evidence = []
    for record in android.map_data.values():
        slots = {slot: f"mc{ref['mc_id']}_{ref['variant']}" for slot, ref in record.slots.items()}
        if not targets.keys() & slots.values():
            continue
        candidates = by_identity[record.map_id, record.width, record.height]
        for plane, words in enumerate(record.layers):
            if words is None:
                continue
            for index, word in enumerate(words):
                slot, tile = divmod(word, 256)
                target = slots.get(slot)
                if tile not in targets.get(target, ()):
                    continue
                evidence.append({"target": target, "tile": tile,
                    "xy": [index % record.width, index // record.width], "android_plane": plane,
                    "android_map": record.id, "android_map_sha256": record.raw_sha256,
                    "android_stack": stack(record, index),
                    "mobile_candidates": [{"map": candidate.id, "map_sha256": candidate.raw_sha256,
                                           "stack": stack(candidate, index)} for candidate in candidates]})
    return {"pairing": "Same public map ID and dimensions. Check geometry and lineage before accepting a candidate.",
            "android_maps_read": len(android.map_data), "mobile_maps_read": len(mobile.map_data),
            "read_warnings": len(android.warnings) + len(mobile.warnings), "occurrences": evidence}


def audit(sources, base, context, catalog=None, preview_dir=None, verify_encoding=False, usage=None):
    rows = []
    for default in (catalog if catalog is not None else approved_catalog()).items:
        if default.kind != "tileset":
            continue
        stem = f"mc{default.target['id']}_{default.target.get('variant', 0)}"
        row = {"target": stem}
        try:
            original = base.original_image(stem)
            if original is None:
                raise ValueError("Android reference texture is unavailable")
            item = bind_source(default, sources, context)
            configured_fill = bool(item.options.get("fill_from_android", True))
            item.options["fill_from_android"] = False
            trace = TileProvenance()
            converted = convert_item(item, sources, base, context, encode_files=verify_encoding, tile_trace=trace)
            coverage = cell_coverage(original, converted.image)
            retained = sorted(y * 16 + x for (x, y), data in trace.cells.items()
                              if data["action"] == RETAINED_ANDROID)
            coverage["retained_android_cells"] = retained
            coverage["mobile_visible_cells"] -= len(retained)
            row.update(source=deepcopy(default.source), configured_android_backfill=configured_fill,
                       android_sha256=fingerprint(original), mobile_output_sha256=fingerprint(converted.image),
                       coverage=coverage, notes=converted.notes)
            row["hidden_by_backfill"] = row["coverage"]["missing_mobile_cells"] if configured_fill else []
            if usage is not None:
                target_usage = usage["references"].get(stem, {"map_records": 0, "cells": {}})
                row["indexed_map_records"] = target_usage["map_records"]
                row["gaps_referenced_by_maps_or_frames"] = {
                    t: target_usage["cells"][t] for t in row["coverage"]["missing_mobile_cells"]
                    if t in target_usage["cells"]}
                if retained:
                    row["retained_android_cells_referenced_by_maps_or_frames"] = {
                        t: target_usage["cells"][t] for t in retained if t in target_usage["cells"]}
            if verify_encoding:
                if converted.container == "ICP":
                    decoded, logical, nearest = decode_icp_engine(converted.raw)
                    metadata_ok = logical == converted.logical and nearest == bool(converted.filter)
                else:
                    decoded = decode_container(converted.raw)
                    metadata_ok = (converted.container != "INP" or
                                   converted.raw[3] == converted.filter)
                row["encoding"] = {"container": converted.container,
                    "logical_size": list(converted.logical), "filter": converted.filter,
                    "exact_visible_rgba_roundtrip": fingerprint(_clean_transparent(decoded)) ==
                        fingerprint(_clean_transparent(converted.image)),
                    "metadata_roundtrip": metadata_ok}
            if preview_dir:
                preview_dir.mkdir(parents=True, exist_ok=True)
                converted.image.save(preview_dir / f"{stem}.png")
        except (ValueError, KeyError, LookupError, OSError) as exc:
            row["error"] = str(exc)
        rows.append(row)
    return {"schema": "fforacle-tileset-conversion-audit-v1", "rows": rows,
            "summary": {"approved_tilesets": len(rows),
                "unavailable": sum("error" in row for row in rows),
                "sheets_with_mobile_gaps": sum(bool(row.get("coverage", {}).get("missing_mobile_cells")) for row in rows),
                "missing_mobile_cells": sum(len(row.get("coverage", {}).get("missing_mobile_cells", [])) for row in rows),
                "sheets_with_retained_android_cells": sum(
                    bool(row.get("coverage", {}).get("retained_android_cells")) for row in rows),
                "retained_android_cells": sum(len(row.get("coverage", {}).get("retained_android_cells", []))
                                               for row in rows),
                "sheets_with_extra_visible_cells": sum(
                    bool(row.get("coverage", {}).get("extra_visible_cells")) for row in rows),
                "cells_hidden_by_configured_backfill": sum(len(row.get("hidden_by_backfill", [])) for row in rows),
                "referenced_gaps": sum(len(row.get("gaps_referenced_by_maps_or_frames", {})) for row in rows),
                "encoding_failures": sum(not all(row.get("encoding", {}).get(key, True) for key in
                    ("exact_visible_rgba_roundtrip", "metadata_roundtrip")) for row in rows)}}


def build_portset(result, catalog, *, hybrid=False):
    """Select whole-sheet conversions for ordinary Port Output/CLI builds."""
    usable = {row["target"] for row in result["rows"]
              if "error" not in row and all(row.get("encoding", {}).get(key, True) for key in
                  ("exact_visible_rgba_roundtrip", "metadata_roundtrip"))
              and not row["coverage"].get("extra_visible_cells")
              and (hybrid or not (row["coverage"]["missing_mobile_cells"] or
                                  row["coverage"].get("retained_android_cells")))}
    items = []
    for default in catalog.items:
        if default.kind != "tileset" or target_stem(default) not in usable:
            continue
        item = deepcopy(default)
        item.options["fill_from_android"] = hybrid
        items.append(item)
    name = "Reviewed tilesets with Android gap backfill" if hybrid else "Complete reviewed Mobile tilesets"
    return PortSet(name=name, items=items,
                   notes="Use with the same Mobile scratchpads and Android base verified by the audit.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sp", type=Path, nargs="+", required=True, help="Mobile chapter scratchpads")
    parser.add_argument("--proper", type=Path, required=True, help="Extracted Android assets")
    parser.add_argument("--raw", type=Path, help="Optional raw OBB extraction for native containers/references")
    parser.add_argument("--out", type=Path, required=True, help="Metadata-only audit JSON")
    parser.add_argument("--preview-dir", type=Path, help="Optional local-only Mobile PNG outputs")
    parser.add_argument("--verify-encoding", action="store_true", help="Encode/decode every reviewed output")
    parser.add_argument("--map-coverage", action="store_true", help="Identify gaps reached by indexed maps or chip frames")
    parser.add_argument("--compare-stacks", action="append", nargs="+", metavar="TARGET_OR_CELL",
                        help="Compare map plane references and alpha for a target and tile IDs, e.g. mc6_0 60 62")
    parser.add_argument("--portset-out", type=Path, help="Save a port set of complete, reviewed tilesets")
    parser.add_argument("--hybrid-portset", action="store_true",
                        help="Include partial reviewed sheets and fill their gaps from Android")
    args = parser.parse_args(argv)
    if args.hybrid_portset and not args.portset_out:
        parser.error("--hybrid-portset requires --portset-out")
    stack_targets = defaultdict(set)
    for target, *cells in args.compare_stacks or ():
        if not re.fullmatch(r"mc\d+_\d+", target) or not cells or any(
                not tile.isdecimal() or not 0 <= int(tile) < 256 for tile in cells):
            parser.error("--compare-stacks requires mcID_VARIANT followed by tile IDs in 0–255")
        stack_targets[target].update(map(int, cells))
    inputs = [p.resolve() for p in args.sp] + [args.proper.resolve()]
    if args.raw:
        inputs.append(args.raw.resolve())
    outputs = [p.resolve() for p in (args.out, args.preview_dir, args.portset_out) if p is not None]
    if len(outputs) != len(set(outputs)):
        parser.error("Each output must have a different path")
    if any(out == src or src in out.parents or out in src.parents for out in outputs for src in inputs):
        parser.error("Outputs must be separate from source files/directories")
    if any(not p.exists() for p in inputs):
        parser.error("One or more source paths do not exist")
    slots, paths, mobile_slots = {}, {}, {}
    identities = []
    for path in args.sp:
        files = parse_sp(path)
        mobile_slots[path.stem] = files
        for name in dict.fromkeys((path.stem, slot_label(path.stem))):
            slots[name], paths[name] = files, str(path)
        identities.append({"chapter": path.stem,
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    sources = MobileSources(slots)
    base = AndroidBase(raw=FolderFiles(args.raw) if args.raw else None, proper=FolderFiles(args.proper))
    data_dir = Path(__file__).resolve().parents[1] / "data"
    context = {"sp_paths": paths,
               "tileset_builds": json.loads((data_dir / "custom_palettes.json").read_text(encoding="utf-8"))}
    maps = capture_android_maps(base.proper) if args.map_coverage or stack_targets else None
    usage = indexed_map_usage(base.proper, corpus=maps) if args.map_coverage else None
    catalog = approved_catalog()
    result = audit(sources, base, context, catalog=catalog, preview_dir=args.preview_dir,
                   verify_encoding=args.verify_encoding or bool(args.portset_out), usage=usage)
    if usage is not None:
        result["map_census"] = {key: value for key, value in usage.items() if key != "references"}
    if stack_targets:
        result["map_stack_evidence"] = map_stack_evidence(maps, mobile_slots, sources, base, stack_targets)
    result["source_scratchpads"] = sorted(identities, key=lambda x: x["chapter"])
    if args.portset_out:
        portset = build_portset(result, catalog, hybrid=args.hybrid_portset)
        # These local path hints also resolve secondary donors in linked layouts.
        portset.sources = {path.stem: str(path.resolve()) for path in args.sp}
        args.portset_out.parent.mkdir(parents=True, exist_ok=True)
        save_portset(portset, args.portset_out)
        result["summary"]["exported_portset_items"] = len(portset.items)
    # Error strings can come from loaders; redact supplied machine locations.
    text = json.dumps(result, indent=2, ensure_ascii=False)
    for path in sorted(inputs + [data_dir.parent], key=lambda p: len(str(p)), reverse=True):
        for spelling in {str(path), path.as_posix()}:
            text = text.replace(json.dumps(spelling, ensure_ascii=False)[1:-1], "<source-or-repository>")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    return 1 if any(result["summary"][key] for key in
                    ("unavailable", "encoding_failures", "sheets_with_extra_visible_cells")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
