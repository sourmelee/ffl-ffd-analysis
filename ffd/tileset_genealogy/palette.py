"""Explainable palette-independent Mobile evidence, above existing family answers.

Equal colour partitions plus equal alpha prove a per-tile bijective recolour.
They do not establish conceptual identity or a globally consistent sheet palette.
Recolour edges never merge canonical pixel classes or authoritative families.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
from itertools import combinations


def _color_mapping(matches, colors):
    forward, reverse, examples = {}, {}, []
    checked = conflicts = missing = ambiguous = unresolved = 0
    for src, dst in matches:
        if len(src) != 1 or len(dst) != 1:
            ambiguous += 1
        # Repeated identical colour patterns can validate a palette mapping
        # without choosing which historical duplicate cell corresponds to which.
        src_colors = {tuple(tuple(c) for c in colors[t.id]) for t in src if t.id in colors}
        dst_colors = {tuple(tuple(c) for c in colors[t.id]) for t in dst if t.id in colors}
        if any(t.id not in colors for t in src + dst):
            missing += 1
            continue
        if len(src_colors) != 1 or len(dst_colors) != 1:
            unresolved += 1
            continue
        a, b = next(iter(src_colors)), next(iter(dst_colors))
        if not a or not b or len(a) != len(b):
            missing += 1
            continue
        checked += 1
        for left, right in zip(a, b):
            left, right = tuple(left), tuple(right)
            if left[3] == 0:  # Hidden RGB has no preservation meaning.
                continue
            conflict = ((left in forward and forward[left] != right)
                        or (right in reverse and reverse[right] != left))
            if conflict:
                conflicts += 1
                if len(examples) < 12:
                    examples.append({"source_cell": src[0].cell,
                        "destination_cell": dst[0].cell,
                        "source_rgba": left, "destination_rgba": right,
                        "previous_destination": forward.get(left),
                        "previous_source": reverse.get(right)})
            else:
                forward[left] = right
                reverse[right] = left
    status = ("conflicting" if conflicts else "incomplete" if missing or unresolved
              else "consistent_on_all_shared_topologies" if checked else "unavailable")
    return {"status": status, "checked_color_pattern_pairs": checked,
            "ambiguous_occurrence_groups": ambiguous, "unresolved_color_groups": unresolved,
            "missing_color_sequences": missing,
            "conflict_count": conflicts, "conflict_examples": examples,
            "mapping_rgba": [{"source": a, "destination": b}
                              for a, b in sorted(forward.items())]}


def compare_palette_sheets(left, right, colors, *, min_shared=4, min_coverage=0.5):
    """Return a review edge only when exact pixels leave recolour alternatives.

    Alpha-mask equality alone is never used to propose these edges.
    """
    a, b, informative = defaultdict(list), defaultdict(list), set()
    for tiles, dest in ((left, a), (right, b)):
        for tile in tiles:
            if tile.topology and not tile.transparent:
                dest[tile.topology].append(tile)
                if tile.informative:
                    informative.add(tile.topology)
    shared = set(a) & set(b)
    support = shared & informative
    if len(support) < min_shared:
        return None
    ca, cb = len(shared) / len(a), len(shared) / len(b)
    recoloured = []
    pairs = []
    for key in sorted(shared):
        src, dst = a[key], b[key]
        pairs.append((src, dst))
        src_exact, dst_exact = {t.exact for t in src}, {t.exact for t in dst}
        # Exact matches already account for equal pixel classes on both sides.
        if src_exact == dst_exact:
            continue
        ambiguous = len(src) != 1 or len(dst) != 1
        recoloured.append({"canonical_geometry": "geometry/" + key,
            "source_cells": [t.cell for t in src],
            "destination_cells": [t.cell for t in dst],
            "method": "PALETTE_MOBILE", "score": 1.0, "confidence": "MEDIUM",
            "evidence_types": ["palette_shape"],
            "exact_shared_tiles": ["tile/" + h for h in sorted(src_exact & dst_exact)],
            "occurrence_identity": "AMBIGUOUS" if ambiguous else "unique_in_pair",
            "reordered": not ambiguous and (src[0].column, src[0].row) != (
                dst[0].column, dst[0].row)})
    if not recoloured:
        return None
    mapping = _color_mapping(pairs, colors)
    same_counts = Counter({k: len(v) for k, v in a.items()}) == Counter(
        {k: len(v) for k, v in b.items()})
    global_bijection = mapping["status"] == "consistent_on_all_shared_topologies"
    if set(a) == set(b) and same_counts and global_bijection:
        relation = "palette_only_revision_candidate"
    elif set(a) < set(b) and global_bijection:
        relation = "palette_subset_candidate"
    elif set(b) < set(a) and global_bijection:
        relation = "palette_superset_candidate"
    else:
        relation = ("palette_overlap_candidate" if max(ca, cb) >= min_coverage
                    else "weak_palette_relation")
    return {"relation": relation, "interpretation": "possible palette-independent family relation",
        "confidence": "MEDIUM" if global_bijection else "LOW",
        "score": round(min(ca, cb), 6), "historical_descent": "not_established",
        "evidence_types": ["palette_shape"], "used_for_family_grouping": False,
        "source_unique_topologies": len(a), "destination_unique_topologies": len(b),
        "shared_topologies": len(shared), "informative_shared_topologies": len(support),
        "source_coverage": round(ca, 6), "destination_coverage": round(cb, 6),
        "source_unmatched_topologies": len(set(a) - set(b)),
        "destination_new_topologies": len(set(b) - set(a)),
        "recoloured_topology_groups": len(recoloured),
        "ambiguous_recolour_groups": sum(m["occurrence_identity"] == "AMBIGUOUS" for m in recoloured),
        "global_color_mapping": mapping, "matches": recoloured}


def _native_palettes(corpus, sheets):
    ordered, unordered = defaultdict(list), defaultdict(list)
    for sheet in sheets:
        palette = sheet.metadata.get("palette", {})
        colors = palette.get("colors_rgb")
        if not palette.get("native") or not colors:
            continue
        blob = bytes(channel for color in colors for channel in color)
        order_hash = hashlib.sha256(blob).hexdigest()
        sorted_blob = bytes(channel for color in sorted(tuple(c) for c in colors) for channel in color)
        color_hash = hashlib.sha256(sorted_blob).hexdigest()
        rec = {"sheet": sheet.id, "chapter": sheet.chapter,
               "palette_index": sheet.palette, "color_count": len(colors),
               "ordered_sha256": order_hash}
        ordered[order_hash].append(rec)
        unordered[color_hash].append(rec)
    groups = []
    for key, occurrences in sorted(ordered.items()):
        chapters = sorted({r["chapter"] for r in occurrences})
        groups.append({"id": "native_palette/" + key, "ordered_sha256": key,
            "relation": "native_palette_table_exact", "confidence": "HIGH",
            "occurrences": occurrences, "chapters": chapters,
            "survives_other_chapter": len(chapters) > 1,
            "target_chapter_shipping_implied": False})
    reorder = [{"color_multiset_sha256": h,
                "relation": "native_palette_colors_reordered", "confidence": "HIGH",
                "occurrences": entries, "indices_interchangeable": False}
        for h, entries in sorted(unordered.items())
        if len({e["chapter"] for e in entries}) > 1
        and len({e["ordered_sha256"] for e in entries}) > 1]
    # A manually authored record stays manual even if the same native table exists.
    custom = corpus.manual_evidence.get("custom_palettes.json", {})
    comparisons = []
    for chapter, entries in sorted(custom.get("entries", {}).items()):
        for entry, record in sorted(entries.items()):
            for index, palette in enumerate(record.get("palettes", [])):
                colors = palette.get("colors", [])
                try:
                    key = hashlib.sha256(bytes(channel for c in colors for channel in c)).hexdigest()
                except (TypeError, ValueError):
                    continue
                comparisons.append({"chapter": chapter, "cpk_entry": entry,
                    "custom_palette_index": index,
                    "origin": "MANUAL_RECONSTRUCTION", "origin_reclassified": False,
                    "native_exact_tables": [r["sheet"] for r in ordered.get(key, [])],
                    "target_chapter_shipping_implied": False})
    return groups, reorder, comparisons


def add_palette_analysis(report, corpus, *, min_shared=4, min_coverage=0.5, inventory_only=False):
    """Augment an exact report; preserve its exact graph and manual decisions."""
    mobile = sorted((s for s in corpus.sheets if s.platform == "mobile"), key=lambda s: s.id)
    sheets = {s.id: s for s in mobile}
    by_sheet, geometry = defaultdict(list), defaultdict(list)
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        if tile.sheet_id in sheets:
            by_sheet[tile.sheet_id].append(tile)
            if tile.topology:
                geometry[tile.topology].append(tile)
    groups = []
    palette_only_hashes = palette_only_occurrences = 0
    exact_with_palette_donor = set()
    for key, members in sorted(geometry.items()):
        chapters = sorted({sheets[t.sheet_id].chapter for t in members})
        pixel_classes = sorted({t.exact for t in members})
        eligible = members[0].informative and len(chapters) > 1
        by_exact_chapters = defaultdict(set)
        for tile in members:
            by_exact_chapters[tile.exact].add(sheets[tile.sheet_id].chapter)
        geometry_only = [t for t in members if eligible and len(by_exact_chapters[t.exact]) == 1]
        if eligible:
            exact_with_palette_donor.update(pixel_classes)
        palette_only_hashes += len({t.exact for t in geometry_only})
        palette_only_occurrences += len(geometry_only)
        groups.append({"id": "geometry/" + key,
            "method": "first_seen_color_partition_with_exact_alpha",
            "evidence_types": ["palette_shape"], "confidence": "MEDIUM",
            "informative": members[0].informative, "transparent": members[0].transparent,
            "mobile_chapters": chapters, "canonical_pixel_tiles": ["tile/" + h for h in pixel_classes],
            "occurrences": [t.id for t in members],
            "geometry_only_occurrences": [t.id for t in geometry_only],
            "conceptual_identity_established": False})
    postings = {key: sorted({t.sheet_id for t in members if t.informative})
                for key, members in geometry.items()}
    counts = Counter()
    if not inventory_only:
        for members in postings.values():
            for a, b in combinations(members, 2):
                if sheets[a].chapter != sheets[b].chapter:
                    counts[a, b] += 1
    family_of = {s: f["id"] for f in report["canonical_families"] for s in f["mobile_sheets"]}
    edges, conflicts = [], []
    for (a, b), support in sorted(counts.items()):
        if support < min_shared:
            continue
        edge = compare_palette_sheets(by_sheet[a], by_sheet[b], corpus.topology_colors,
                                      min_shared=min_shared, min_coverage=min_coverage)
        if edge is None:
            continue
        ma, mb = (sheets[s].metadata.get("android_mapping", {}) for s in (a, b))
        manual_conflict = (ma.get("manual_confirmed") and mb.get("manual_confirmed")
                           and ma["mc_id"] != mb["mc_id"])
        if manual_conflict:
            conflicts.append({"kind": "palette_shape_vs_manual_families", "source": a,
                "destination": b, "action": "retained_manual_families_no_merge"})
        elif (ma.get("manual_confirmed") and mb.get("manual_confirmed")
              and ma["mc_id"] == mb["mc_id"]):
            edge["evidence_types"].append("manual_override")
        edges.append({"source": a, "destination": b,
            "source_family": family_of.get(a), "destination_family": family_of.get(b),
            "manual_family_conflict": bool(manual_conflict), **edge})
    native, reordered, custom = _native_palettes(corpus, mobile)
    report["milestone"] = 2
    report["methods"]["palette_independent"] = "COMPLETE"
    report["policy"]["palette_shape"] = "first_seen_color_partition_and_exact_alpha"
    report["policy"]["palette_candidates_merge_families"] = False
    report["canonical_geometries"] = groups
    report["palette_relationships"] = edges
    report["native_palette_groups"] = native
    report["native_palette_reorderings"] = reordered
    report["custom_palette_native_comparisons"] = custom
    report["disagreements"].extend(conflicts)
    report["summary"].update({
        "palette_only_mobile_pixel_classes": palette_only_hashes,
        "palette_only_mobile_occurrences": palette_only_occurrences,
        "palette_candidate_sheet_pairs": len(edges),
        "palette_only_revision_candidates": sum(e["relation"] == "palette_only_revision_candidate" for e in edges),
        "palette_mapping_conflicting_pairs": sum(e["global_color_mapping"]["status"] == "conflicting" for e in edges),
        "palette_manual_family_conflicts": len(conflicts),
        "distinct_native_palette_tables": len(native),
        "native_palette_tables_surviving_other_chapters": sum(g["survives_other_chapter"] for g in native),
        "native_palette_reordering_groups": len(reordered),
        "custom_palettes_with_native_table_equivalent": sum(bool(c["native_exact_tables"]) for c in custom),
    })
    # Per-pixel exact classification wins even when many recolours also exist.
    for canonical in report["canonical_tiles"]:
        canonical["mobile_match_confidence"] = (
            "HIGH" if canonical["mobile_match"] == "EXACT_MOBILE" else "UNKNOWN")
        if canonical["mobile_match"] != "EXACT_MOBILE" and canonical["exact_rgba_sha256"] in exact_with_palette_donor:
            canonical["mobile_match"] = "PALETTE_MOBILE"
            canonical["mobile_match_confidence"] = "MEDIUM"
    return report
