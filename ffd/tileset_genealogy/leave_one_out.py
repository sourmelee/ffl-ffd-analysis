"""Held-out chapter evaluation with independently rebuilt, auditable donor indexes.

The target is an evaluation oracle, never a donor. No full-corpus genealogy,
manual mapping, saved recipe, or target palette is used to construct an index.
This measures surviving material, not reconstruction of a missing map layout.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path

from PIL import Image

from . import SCHEMA_VERSION
from .fingerprints import fingerprint
from .model import Corpus, Provenance

ANDROID_PROJECTION = "pillow_nearest_2x_32_to_16_v1"


@dataclass
class DonorIndex:
    excluded_chapters: tuple
    sheets: dict = field(default_factory=dict)
    exact: dict = field(default_factory=lambda: defaultdict(list))
    topology: dict = field(default_factory=lambda: defaultdict(list))
    palettes: dict = field(default_factory=lambda: defaultdict(list))
    palette_colors: dict = field(default_factory=lambda: defaultdict(list))


@dataclass
class AndroidIndex:
    exact: dict = field(default_factory=lambda: defaultdict(list))
    topology: dict = field(default_factory=lambda: defaultdict(list))
    assessed_cells: int = 0
    unavailable_sheets: list = field(default_factory=list)
    available_sheets: int = 0


def excluded_identities(corpus, target_chapter):
    """Identical source artifacts cannot become donors through renamed aliases."""
    chapters = {s.chapter for s in corpus.sheets if s.platform == "mobile"}
    if target_chapter not in chapters:
        raise ValueError(f"Unknown or unreadable target chapter: {target_chapter}")
    by_hash, by_path = defaultdict(set), defaultdict(set)
    for source in corpus.sources:
        if source.get("role") != "mobile":
            continue
        chapter = source.get("chapter")
        if chapter not in chapters:
            continue
        if source.get("sha256"):
            by_hash[source["sha256"]].add(chapter)
        if source.get("kind") == "file" and source.get("path"):
            by_path[os.path.normcase(str(Path(source["path"]).resolve()))].add(chapter)
    # Transitive closure also covers duplicate labels supplied through aliases.
    excluded = {target_chapter}
    groups = list(by_hash.values()) + list(by_path.values())
    while True:
        before = len(excluded)
        for group in groups:
            if group & excluded:
                excluded.update(group)
        if len(excluded) == before:
            return tuple(sorted(excluded))


def _palette(sheet):
    p = sheet.metadata.get("palette", {})
    colors = p.get("colors_rgb")
    if not p.get("native") or not colors:
        return None
    try:
        # Recompute from the observed table; never trust cached/full-corpus labels.
        colors = [tuple(c) for c in colors]
        if any(len(c) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in c)
               for c in colors):
            return None
        ordered = hashlib.sha256(bytes(v for c in colors for v in c)).hexdigest()
        unordered = hashlib.sha256(bytes(v for c in sorted(colors) for v in c)).hexdigest()
    except (TypeError, ValueError):
        return None
    return {"sheet": sheet.id, "chapter": sheet.chapter,
            "palette_index": sheet.palette, "color_count": len(colors),
            "ordered_sha256": ordered, "color_multiset_sha256": unordered}


def build_donor_index(corpus: Corpus, target_chapter: str) -> DonorIndex:
    excluded = excluded_identities(corpus, target_chapter)
    index = DonorIndex(excluded)
    for sheet in sorted(corpus.sheets, key=lambda s: s.id):
        if sheet.platform != "mobile" or sheet.chapter in excluded:
            continue  # Exclusion happens BEFORE reading palette/mapping metadata.
        index.sheets[sheet.id] = sheet
        palette = _palette(sheet)
        if palette:
            index.palettes[palette["ordered_sha256"]].append(palette)
            index.palette_colors[palette["color_multiset_sha256"]].append(palette)
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        if tile.sheet_id not in index.sheets or tile.transparent:
            continue
        index.exact[tile.exact].append(tile.id)
        if tile.informative and tile.topology:
            index.topology[tile.topology].append(tile.id)
    return index


def build_android_index(corpus: Corpus) -> AndroidIndex:
    """Explicitly derived evaluation references; never insert into Mobile buckets.

    Only the fixed 32px -> 16px nearest-neighbour transform is supported. A hit
    measures projected pixels/geometry, not native Mobile provenance or a redraw.
    """
    index = AndroidIndex()
    for sheet in sorted(corpus.sheets, key=lambda s: s.id):
        if sheet.platform != "android":
            continue
        image = corpus.images.get(sheet.id)
        if image is None or (sheet.cell_width, sheet.cell_height) != (32, 32):
            index.unavailable_sheets.append(sheet.id)
            continue
        if image.size != (sheet.width, sheet.height):
            index.unavailable_sheets.append(sheet.id)
            continue
        index.available_sheets += 1
        for row in range(sheet.height // 32):
            for col in range(sheet.width // 32):
                cell = row * sheet.columns + col
                projected = image.crop((col*32, row*32, col*32+32, row*32+32)).resize(
                    (16, 16), Image.Resampling.NEAREST)
                fp = fingerprint(projected)
                index.assessed_cells += 1
                if fp["transparent"]:
                    continue
                occurrence = f"{sheet.id}/cell/{cell}"
                index.exact[fp["exact"]].append(occurrence)
                if fp["informative"]:
                    index.topology[fp["topology"]].append(occurrence)
    return index


def _palette_results(target_sheets, donors):
    targets = defaultdict(list)
    unknown = []
    for sheet in target_sheets:
        palette = _palette(sheet)
        if palette is None:
            unknown.append(sheet.id)
        else:
            targets[palette["ordered_sha256"]].append(palette)
    results = []
    for key, records in sorted(targets.items()):
        exact = donors.palettes.get(key, [])
        reordered = donors.palette_colors.get(records[0]["color_multiset_sha256"], [])
        status = ("GENUINE_OTHER_MOBILE_TABLE" if exact else
                  "GENUINE_COLORS_ORDER_REQUIRES_RECONSTRUCTION" if reordered else
                  "NO_SURVIVING_NATIVE_TABLE")
        results.append({"target_ordered_sha256": key, "targets": records,
            "status": status, "donors": exact or reordered,
            "target_table_values_used_in_donor_index": False,
            "target_index_compatibility_established": False})
    return results, unknown


def simulate_chapter(corpus: Corpus, target_chapter: str, *, android_index=None):
    donors = build_donor_index(corpus, target_chapter)
    target_sheets = sorted((s for s in corpus.sheets if s.platform == "mobile"
                           and s.chapter == target_chapter), key=lambda s: s.id)
    target_ids = {s.id for s in target_sheets}
    targets = defaultdict(list)
    transparent = 0
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        if tile.sheet_id not in target_ids:
            continue
        if tile.transparent:
            transparent += 1
        else:
            targets[tile.exact].append(tile)
    groups, evaluated = {}, []
    counts, weighted = Counter(), Counter()
    android_exact = android_geometry = 0
    for key, occurrences in sorted(targets.items()):
        target = occurrences[0]
        ids = donors.exact.get(key)
        group, method, grade, confidence = None, "UNRESOLVED", Provenance.UNKNOWN, "UNKNOWN"
        if ids:
            group, method = "mobile_exact/" + key, "EXACT_OTHER_MOBILE"
            grade, confidence = Provenance.GENUINE_OTHER_MOBILE, "HIGH"
        elif target.informative and target.topology and donors.topology.get(target.topology):
            ids = donors.topology[target.topology]
            group, method = "mobile_geometry/" + target.topology, "MOBILE_RECOLOUR_CANDIDATE"
            grade, confidence = Provenance.MOBILE_GEOMETRY_REPALETTED, "MEDIUM"
        elif android_index is not None and android_index.exact.get(key):
            ids = android_index.exact[key]
            group, method = "android_projection_exact/" + key, "ANDROID_PROJECTED_PIXELS"
            grade, confidence = Provenance.ANDROID_DERIVED, "HIGH"
            android_exact += 1
        elif (android_index is not None and target.informative and target.topology
              and android_index.topology.get(target.topology)):
            ids = android_index.topology[target.topology]
            group, method = "android_projection_geometry/" + target.topology, "ANDROID_PROJECTED_RECOLOUR_CANDIDATE"
            grade, confidence = Provenance.ANDROID_DERIVED, "MEDIUM"
            android_geometry += 1
        category = {Provenance.GENUINE_OTHER_MOBILE: "exact_other_mobile",
                    Provenance.MOBILE_GEOMETRY_REPALETTED: "mobile_geometry_repaletted",
                    Provenance.ANDROID_DERIVED: "android_derived", Provenance.UNKNOWN: "unresolved"}[grade]
        counts[category] += 1
        weighted[category] += len(occurrences)
        if group and group not in groups:
            groups[group] = {"platform": "android" if grade == Provenance.ANDROID_DERIVED else "mobile",
                "method": method, "occurrences": sorted(ids), "occurrence_count": len(ids),
                "occurrence_identity": "AMBIGUOUS" if len(ids) > 1 else "single_surviving_occurrence",
                "projection": ANDROID_PROJECTION if grade == Provenance.ANDROID_DERIVED else None}
        evaluated.append({"target_exact_sha256": key, "target_topology_sha256": target.topology,
            "targets": [t.id for t in occurrences], "target_occurrence_count": len(occurrences),
            "provenance": grade.value, "method": method, "confidence": confidence,
            "donor_group": group, "donor_occurrence_identity": groups[group]["occurrence_identity"] if group else None,
            "requires_palette_application_or_reconstruction": method in (
                "MOBILE_RECOLOUR_CANDIDATE", "ANDROID_PROJECTED_RECOLOUR_CANDIDATE"),
            "historical_identity_established": False,
            "evaluation_target_pixels_available_to_writer": False})
    palettes, unknown_palettes = _palette_results(target_sheets, donors)
    categories = ("exact_other_mobile", "mobile_geometry_repaletted", "android_derived", "unresolved")
    summary = {"unique_visible_tiles": len(targets), "visible_cell_occurrences": sum(map(len, targets.values())),
        "transparent_cell_occurrences_excluded": transparent,
        **{k: counts[k] for k in categories},
        "cell_occurrence_counts": {k: weighted[k] for k in categories},
        "android_exact_projection": android_exact, "android_recolour_projection_candidates": android_geometry,
        "unique_native_palette_tables": len(palettes),
        "native_palettes_found_elsewhere": sum(p["status"] == "GENUINE_OTHER_MOBILE_TABLE" for p in palettes),
        "native_palettes_requiring_order_reconstruction": sum(p["status"] == "GENUINE_COLORS_ORDER_REQUIRES_RECONSTRUCTION" for p in palettes),
        "native_palettes_without_surviving_table": sum(p["status"] == "NO_SURVIVING_NATIVE_TABLE" for p in palettes),
        "sheets_with_unknown_native_palette": len(unknown_palettes)}
    assert sum(counts.values()) == len(targets)
    assert sum(weighted.values()) == summary["visible_cell_occurrences"]
    return {"target_chapter": target_chapter, "excluded_chapters": list(donors.excluded_chapters),
        "donor_chapters": sorted({s.chapter for s in donors.sheets.values()}),
        "donor_sheets": sorted(donors.sheets),
        "exclusion": {"chapter_and_source_aliases_excluded_before_indexing": True,
            "target_palette_table_in_donor_index": False,
            "manual_mappings_or_recipes_used": False, "full_corpus_family_graph_used": False},
        "summary": summary, "tiles": evaluated, "donor_groups": dict(sorted(groups.items())),
        "palettes": palettes, "unknown_native_palette_sheets": unknown_palettes,
        "android_assessment": ("NOT_ASSESSED" if android_index is None else
            "PARTIAL_PROJECTED_REFERENCE" if android_index.unavailable_sheets else
            "PROJECTED_REFERENCE_ONLY" if android_index.available_sheets else "NO_ANDROID_INPUT"),
        "manual_intervention": "NOT_ASSESSED_unresolved_is_not_proof_of_impossibility",
        "missing_map_layout_reconstruction": "NOT_ASSESSED"}


def build_leave_one_out_report(corpus: Corpus, chapters=None, *, include_android=True):
    available = sorted({s.chapter for s in corpus.sheets if s.platform == "mobile"})
    if not available:
        raise ValueError("Leave-one-out needs at least one readable Mobile chapter")
    selected = available if chapters is None else sorted(set(
        [chapters] if isinstance(chapters, str) else chapters))
    if not selected:
        raise ValueError("At least one target chapter is required")
    invalid = set(selected) - set(available)
    if invalid:
        raise ValueError("Unknown or unreadable target chapters: " + ", ".join(sorted(invalid)))
    android = build_android_index(corpus) if include_android else None
    results = [simulate_chapter(corpus, chapter, android_index=android) for chapter in selected]
    # Deliberately do not serialize manual data or full-corpus match conclusions.
    inventory = [{key: getattr(s, key) for key in ("id", "platform", "source", "chapter", "slot",
        "pack", "entry", "palette", "mc_id", "variant", "width", "height", "cell_width", "cell_height")}
        for s in sorted(corpus.sheets, key=lambda s: s.id)]
    return {"schema_version": SCHEMA_VERSION, "milestone": 3, "mode": "leave-one-out",
        "methods": {"exact": "COMPLETE", "palette_independent": "COMPLETE",
                    "fuzzy": "NOT STARTED", "map_context": "NOT STARTED",
                    "leave_one_out": "COMPLETE"},
        "summary": {"chapters_evaluated": len(results), "available_mobile_chapters": len(available),
            "target_tile_classes_across_folds": sum(r["summary"]["unique_visible_tiles"] for r in results),
            **{key + "_across_folds": sum(r["summary"][key] for r in results)
               for key in ("exact_other_mobile", "mobile_geometry_repaletted", "android_derived", "unresolved")}},
        "sources": sorted(corpus.sources, key=lambda s: s["path"]),
        "tileset_occurrences": inventory,
        "leave_one_out": {"status": "COMPLETE", "experiment_only": True,
            "results": results, "policy": {
                "target_is_evaluation_oracle_only": True,
                "same_source_aliases_excluded": True,
                "donor_indexes_rebuilt_per_fold": True,
                "exact_material_precedes_recolour_and_android": True,
                "recolour_is_review_candidate_not_historical_recovery": True,
                "native_palette_survival_separate_from_tile_index_compatibility": True,
                "manual_recipes_and_family_graphs_excluded": True,
                "no_images_or_palettes_reconstructed": True,
                "no_missing_layout_inferred": True}},
        "android_projection": {"enabled": include_android, "method": ANDROID_PROJECTION,
            "source_dimensions": [32, 32], "derived_dimensions": [16, 16],
            "provenance": Provenance.ANDROID_DERIVED.value,
            "assessed_cells": android.assessed_cells if android else 0,
            "unavailable_sheets": android.unavailable_sheets if android else []},
        "warnings": sorted(corpus.warnings, key=lambda w: (w["source"], w["stage"], w["message"]))}
