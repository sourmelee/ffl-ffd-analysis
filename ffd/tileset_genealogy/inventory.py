"""Read-only adapters over FFOracle's existing container, CPK and map readers."""
from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

from ..containers import load_zip_container, parse_sp
from ..maps.android import parse_android_map_engine
from ..maps.mobile import parse_mpkh_index, scan_mobile_mpk_chunks
from ..maps.mc_overrides import (list_custom_palettes, lookup_cpk_to_mc_override)
from ..sprites.mobile_tile_to_android import (
    ANDROID_TILE_CELL, MOBILE_TILE_CELL, count_cpk_palettes,
    load_android_mc_png, lookup_mc_for_cpk,
)
from ..tilesets.parser import MobileTilesetResolver, parse_mpk_index_mobile
from .fingerprints import add_sheet
from .model import Corpus, Sheet


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def warn(corpus, source, stage, error):
    corpus.warnings.append({"source": str(source), "stage": stage,
                            "message": str(error)})


def source_metadata(path: Path):
    if path.is_dir():
        return {"path": str(path.resolve()), "kind": "directory",
                "sha256": None, "note": "Individual consumed blobs are hashed"}
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path.resolve()), "kind": "file",
            "size_bytes": path.stat().st_size, "sha256": digest}


def read_evidence(data_dir: Path, corpus: Corpus):
    """Read exact JSON, never invoke repair/save helpers on user mappings."""
    for name in ("cpk_to_mc.json", "cpk_to_mc_overrides.json",
                 "custom_palettes.json", "mc_overrides.json"):
        path = data_dir / name
        if not path.exists():
            warn(corpus, path, "evidence", "Missing optional evidence file")
            corpus.manual_evidence[name] = {}
            continue
        try:
            blob = path.read_bytes()
            value = json.loads(blob)
            if not isinstance(value, dict):
                raise ValueError("Evidence root must be a JSON object")
            corpus.manual_evidence[name] = value
            corpus.sources.append({**source_metadata(path), "role": "existing_evidence"})
        except (OSError, ValueError) as exc:
            warn(corpus, path, "evidence", exc)
            corpus.manual_evidence[name] = {}


def mapping_evidence(chapter, entry, palette, statistical, overrides, slot=None):
    """Call current resolution unchanged; expose contrary statistics separately."""
    label = chapter
    manual = lookup_cpk_to_mc_override(overrides, label, entry, palette)
    if manual[0] is None and slot:
        candidate = lookup_cpk_to_mc_override(overrides, slot, entry, palette)
        if candidate[0] is not None:
            label, manual = slot, candidate
    selected = lookup_mc_for_cpk(statistical, label, entry, palette, overrides)
    automated = lookup_mc_for_cpk(statistical, chapter, entry, palette)
    direct = (statistical.get(chapter) or statistical.get(
              chapter.replace(" ", "")) or {}).get(str(entry), {})
    manual_active = selected[2].startswith("override_")
    return {
        "mc_id": selected[0], "variant": selected[1], "source": selected[2],
        "lookup_chapter": label, "manual_confirmed": manual_active,
        "confidence": "HIGH" if manual_active else (
            "LOW" if selected[2] == "numeric_fallback" else "MEDIUM"),
        "evidence_type": "manual_override" if manual_active else (
            "numeric_id_heuristic" if selected[2] == "numeric_fallback"
            else "existing_statistical_match"),
        "automated": {"mc_id": automated[0], "variant": automated[1],
                      "source": automated[2]},
        "stored_statistical_record": direct,
        "stored_palette_candidate": (direct.get("by_palette") or {}).get(str(palette)),
        "manual_statistical_disagreement": bool(manual_active
            and automated[2] != "numeric_fallback" and selected[:2] != automated[:2]),
    }


def inventory_mobile_maps(corpus: Corpus, files: dict, chapter: str):
    boot = files.get("boot_data.dat")
    if not boot:
        return
    packs = parse_mpk_index_mobile(boot)
    if not packs and any(re.fullmatch(r"mpk\d+\.dat", n) for n in files):
        warn(corpus, chapter, "mobile_maps", "No indexed maps; heuristic scan deferred")
    for pack, entries in enumerate(packs):
        name = f"mpk{pack}.dat"
        if name not in files:
            warn(corpus, chapter, "mobile_maps", f"Missing indexed pack {name}")
            continue
        index, offset = [], 0
        for entry, size in entries:
            index.append((entry, offset, size))
            if size <= 0 or offset + size > len(files[name]):
                warn(corpus, chapter, "mobile_maps", f"Out-of-bounds map {pack}:{entry}")
            offset += size
        for item in scan_mobile_mpk_chunks(files[name], index):
            p = item["parsed"]
            corpus.maps.append({
                "id": f"mobile/{chapter}/mpk/{pack}/map/{item['map_id']}",
                "platform": "mobile", "chapter": chapter, "pack": pack,
                "map_id": item["map_id"], "offset": item["offset"],
                "size_bytes": item["chunk_size"], "source_file": name,
                "name": p["name"], "width": p["w"], "height": p["h"],
                "layers": [p["layer0"], p["layer1"]],
                "references": [{"slot": i, "entry": p[f"ts{i}_id"],
                                "palette": p[f"pal{i}"]} for i in (0, 1)
                               if p[f"ts{i}_id"] != 255],
                "evidence": "indexed_map_header", "cross_platform_identity": None,
            })


def inventory_mobile(corpus: Corpus, path: Path, *, slot=None,
                     cache_dir=None, keep_images=False, map_context=False):
    chapter = path.stem
    try:
        source = {**source_metadata(path), "role": "mobile", "chapter": chapter,
                  "slot": slot, "slot_identity": "explicit" if slot else "unassigned"}
        corpus.sources.append(source)
        files = parse_sp(path)
        resolver = MobileTilesetResolver(files)
    except (OSError, ValueError, IndexError, struct.error) as exc:
        warn(corpus, path, "mobile_source", exc)
        return
    corpus.chapters.append({"chapter": chapter, "slot": slot,
        "source": str(path.resolve()), "file_count": len(files),
        "indexed_cpk_entries": len(resolver.cpk_index),
        "cpk_packs_present": sorted(resolver.cpk_files)})
    if not resolver.cpk_index:
        warn(corpus, path, "mobile_source", "No CPK index; boot_data may be absent")
    try:
        inventory_mobile_maps(corpus, files, chapter)
    except (IndexError, ValueError, struct.error) as exc:
        warn(corpus, path, "mobile_maps", exc)
    if map_context:
        from .map_context_sources import capture_mobile
        capture_mobile(corpus, files, chapter)
    for entry, (pack, offset, size) in sorted(resolver.cpk_index.items()):
        if entry == 255:
            continue
        if pack not in resolver.cpk_files:
            warn(corpus, path, "cpk_entry", f"Entry {entry}: missing cpk{pack}.dat")
            continue
        blob = resolver.cpk_files[pack]
        if offset < 0 or size <= 0 or offset + size > len(blob):
            warn(corpus, path, "cpk_entry", f"Entry {entry}: chunk outside source pack")
            continue
        count = count_cpk_palettes(files, entry)
        custom = corpus.manual_evidence.get("custom_palettes.json", {})
        associations = {c: es[str(entry)] for c, es in custom.get("builds", {}).items()
                        if str(entry) in es}
        for palette in range(count):
            try:
                image = resolver.get(entry, palette)
                if image is None:
                    raise ValueError("Existing resolver returned no image")
                nc, colors = resolver.get_palette(entry, palette)
                mapping = mapping_evidence(chapter, entry, palette,
                    corpus.manual_evidence.get("cpk_to_mc.json", {}),
                    corpus.manual_evidence.get("cpk_to_mc_overrides.json", {}), slot)
                sheet = Sheet(
                    id=f"mobile/{chapter}/cpk/{pack}/entry/{entry}/palette/{palette}",
                    platform="mobile", source=str(path.resolve()),
                    width=image.width, height=image.height,
                    cell_width=MOBILE_TILE_CELL, cell_height=MOBILE_TILE_CELL,
                    chapter=chapter, slot=slot, pack=pack, entry=entry, palette=palette,
                    metadata={"source_file": f"cpk{pack}.dat", "offset": offset,
                        "size_bytes": size, "chunk_sha256": sha256(blob[offset:offset+size]),
                        "native_palette_count": count,
                        "palette": {"index": palette, "native": True, "color_count": nc,
                            "colors_rgb": colors, "ordered_sha256": sha256(bytes(
                                channel for color in colors for channel in color))},
                        "material_origin": "GENUINE_MOBILE",
                        "android_mapping": mapping,
                        "custom_palettes": list_custom_palettes(custom, chapter, entry),
                        "saved_build_associations": associations,
                        "saved_build_note": "All chapters retained; converter priority unchanged"})
                add_sheet(corpus, sheet, image, cache_dir, keep_images)
            except (ValueError, IndexError, OSError, TypeError, struct.error) as exc:
                warn(corpus, f"{chapter}/entry/{entry}/palette/{palette}", "cpk_render", exc)


def inventory_android_maps(corpus: Corpus, files: dict):
    for name, blob in sorted(files.items()):
        match = re.fullmatch(r"mpkh(\d+)\.dat", name)
        if not match:
            continue
        group = int(match[1])
        try:
            packs = parse_mpkh_index(blob)
        except (IndexError, ValueError, struct.error) as exc:
            warn(corpus, name, "android_map_index", exc)
            continue
        for pack, entries in enumerate(packs):
            pack_name = f"mpk{group}_{pack}.dat"
            if pack_name not in files:
                warn(corpus, pack_name, "android_maps", "Missing indexed pack")
                continue
            for entry, offset, size in entries:
                if size <= 0 or offset + size > len(files[pack_name]):
                    warn(corpus, pack_name, "android_maps", f"Out-of-bounds map {entry}")
                    continue
                p = parse_android_map_engine(files[pack_name][offset:offset+size])
                if p is None:
                    warn(corpus, pack_name, "android_maps", f"Unparsed map {entry}")
                    continue
                corpus.maps.append({
                    "id": f"android/mpkh/{group}/pack/{pack}/map/{entry}",
                    "platform": "android", "group": group, "pack": pack,
                    "map_id": entry, "source_file": pack_name, "offset": offset,
                    "size_bytes": size, "width": p["w"], "height": p["h"],
                    "layers": p["layer_flags"],
                    "references": [{"slot": i, "mc_id": p[f"mc_id_slot{i}"],
                        "variant": p[f"variant_slot{i}"]} for i in (0, 1)
                        if p[f"mc_id_slot{i}"] >= 0],
                    "evidence": "engine_map_header", "cross_platform_identity": None})


def inventory_android(corpus: Corpus, path: Path, *, cache_dir=None, keep_images=False, map_context=False):
    try:
        corpus.sources.append({**source_metadata(path), "role": "android"})
        # Existing adapter supports decoded folders, ZIPs, and the retail OBB.
        files = load_zip_container(path)
    except (OSError, ValueError, IndexError, struct.error) as exc:
        warn(corpus, path, "android_source", exc)
        return
    inventory_android_maps(corpus, files)
    if map_context:
        from .map_context_sources import capture_android
        capture_android(corpus, files)
    found = 0
    for name, blob in sorted(files.items()):
        match = re.fullmatch(r"mc(\d+)_(\d+)\.png", name)
        if not match:
            continue
        found += 1
        mc, variant = map(int, match.groups())
        try:
            image = load_android_mc_png(files, mc, variant)
            if image is None:
                raise ValueError("Existing Android image reader returned no image")
            sheet = Sheet(id=f"android/mc/{mc}/variant/{variant}", platform="android",
                source=str(path.resolve()), width=image.width, height=image.height,
                cell_width=ANDROID_TILE_CELL, cell_height=ANDROID_TILE_CELL,
                mc_id=mc, variant=variant,
                metadata={"source_file": name, "source_sha256": sha256(blob),
                          "material_origin": "ORIGINAL_ANDROID"})
            add_sheet(corpus, sheet, image, cache_dir, keep_images)
        except (ValueError, OSError) as exc:
            warn(corpus, name, "android_image", exc)
    if not found:
        warn(corpus, path, "android_source", "No flat mc{id}_{variant}.png files found")


def collect(sp_paths=(), android=None, data_dir=None, cache_dir=None, keep_images=False, map_context=False):
    corpus = Corpus()
    if data_dir is not None:
        read_evidence(Path(data_dir), corpus)
    labels = [Path(p).stem for _, p in sp_paths]
    if len(labels) != len(set(labels)):
        raise ValueError("Duplicate source filename chapter identities; use distinct stems")
    for slot, path in sorted(sp_paths, key=lambda pair: (Path(pair[1]).stem, pair[0] or "")):
        inventory_mobile(corpus, Path(path), slot=slot, cache_dir=cache_dir,
                         keep_images=keep_images, map_context=map_context)
    if android is not None:
        inventory_android(corpus, Path(android), cache_dir=cache_dir, keep_images=keep_images,
                          map_context=map_context)
    mobile_refs, android_refs = {}, {}
    for m in corpus.maps:
        for ref in m["references"]:
            key = ((m["chapter"], ref["entry"], ref["palette"])
                   if m["platform"] == "mobile" else (ref["mc_id"], ref["variant"]))
            bucket = mobile_refs if m["platform"] == "mobile" else android_refs
            bucket.setdefault(key, []).append({"map": m["id"], "slot": ref["slot"]})
    for sheet in corpus.sheets:
        key = ((sheet.chapter, sheet.entry, sheet.palette) if sheet.platform == "mobile"
               else (sheet.mc_id, sheet.variant))
        sheet.metadata["map_references"] = (mobile_refs if sheet.platform == "mobile"
                                             else android_refs).get(key, [])
        if sheet.platform == "android":
            sheet.metadata["header_usage"] = ("referenced" if sheet.metadata["map_references"]
                else "not_observed_in_parsed_headers")
    return corpus
