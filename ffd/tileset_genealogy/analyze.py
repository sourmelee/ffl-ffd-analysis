"""Indexed exact content matches and conservative candidate family graphs.

An exact hash proves equal visible pixels, not a unique historical tile identity.
Duplicate occurrences are retained as sets of alternatives, never zipped by cell.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations

from . import SCHEMA_VERSION
from .model import Corpus, Provenance, record
from .palette import add_palette_analysis


def compare_sheets(left, right, *, min_shared=4, min_coverage=0.5):
    """Compare native tiles using sets of visible artwork, independent of order.

    min_shared counts DISTINCT non-flat informative hashes, not repeated cells.
    Subset/superset describe distinct content; multiplicity is recorded separately.
    """
    a, b = defaultdict(list), defaultdict(list)
    informative = set()
    for tiles, dest in ((left, a), (right, b)):
        for t in tiles:
            if not t.transparent:
                dest[t.exact].append(t)
            if t.informative:
                informative.add(t.exact)
    shared = set(a) & set(b)
    support = shared & informative
    if len(support) < min_shared:
        return None
    ca = len(shared) / len(a) if a else 0.0
    cb = len(shared) / len(b) if b else 0.0
    if set(a) == set(b):
        if [(t.exact, t.column, t.row) for t in left] == [
                (t.exact, t.column, t.row) for t in right]:
            relation = "identical"
        elif Counter(t.exact for t in left if not t.transparent) == Counter(
                t.exact for t in right if not t.transparent):
            relation = "reordered"
        else:
            relation = "same_content_different_multiplicity"
    elif set(a) < set(b):
        relation = "subset"
    elif set(b) < set(a):
        relation = "superset"
    else:
        relation = "partial_overlap" if max(ca, cb) >= min_coverage else "weak_relation"
    strong = relation in {"identical", "reordered", "subset", "superset"}
    matches = []
    reordered = 0
    ambiguous = 0
    for key in sorted(shared):
        src, dst = a[key], b[key]
        duplicate = len(src) != 1 or len(dst) != 1
        ambiguous += int(duplicate)
        moved = not duplicate and (src[0].column, src[0].row) != (
            dst[0].column, dst[0].row)
        reordered += int(moved)
        matches.append({"canonical_tile": "tile/" + key,
                        "source_cells": [t.cell for t in src],
                        "destination_cells": [t.cell for t in dst],
                        "method": "EXACT_MOBILE", "score": 1.0,
                        "confidence": "HIGH", "evidence_types": ["exact_pixel"],
                        "occurrence_identity": "AMBIGUOUS" if duplicate else "unique_in_pair",
                        "reordered": moved})
    return {"relation": relation, "confidence": "HIGH" if strong else "LOW",
            "interpretation": "strong family match" if strong else "possible family relation",
            "historical_descent": "not_established", "score": round(min(ca, cb), 6),
            "evidence_types": (["exact_pixel", "sheet_subset"]
                               if relation in {"subset", "superset"} else ["exact_pixel"]),
            "source_unique_visible": len(a), "destination_unique_visible": len(b),
            "shared_unique_visible": len(shared), "informative_shared": len(support),
            "source_coverage": round(ca, 6), "destination_coverage": round(cb, 6),
            "source_unmatched_unique": len(set(a) - set(b)),
            "destination_new_unique": len(set(b) - set(a)),
            "source_visible_cells": sum(map(len, a.values())),
            "destination_visible_cells": sum(map(len, b.values())),
            "ambiguous_hash_groups": ambiguous,
            "reordered_unambiguous_pairs": reordered, "matches": matches}


class _Families:
    def __init__(self, sheets):
        self.parent = {s.id: s.id for s in sheets}
        self.manual = {}
        for s in sheets:
            m = s.metadata.get("android_mapping", {})
            self.manual[s.id] = {m["mc_id"]} if m.get("manual_confirmed") else set()

    def find(self, node):
        if self.parent[node] != node:
            self.parent[node] = self.find(self.parent[node])
        return self.parent[node]

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b:
            return True
        # Content reuse cannot invalidate conflicting human family assignments.
        if self.manual[a] and self.manual[b] and self.manual[a] != self.manual[b]:
            return False
        a, b = sorted((a, b))
        self.parent[b] = a
        self.manual[a] |= self.manual[b]
        return True


def build_report(corpus: Corpus, *, inventory_only=False, min_shared=4, min_coverage=0.5,
                 palette_independent=True):
    if min_shared < 1 or not 0 <= min_coverage <= 1:
        raise ValueError("Invalid matching thresholds")
    sheets = sorted(corpus.sheets, key=lambda s: s.id)
    by_id = {s.id: s for s in sheets}
    if len(by_id) != len(sheets):
        raise ValueError("Duplicate sheet identity")
    by_sheet, buckets = defaultdict(list), defaultdict(list)
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        by_sheet[tile.sheet_id].append(tile)
        buckets[tile.exact].append(tile)
    mobile = [s for s in sheets if s.platform == "mobile"]
    families = _Families(mobile)
    canonical = []
    cross_hashes = cross_occurrences = 0
    for key, occurrences in sorted(buckets.items()):
        native = [t for t in occurrences if by_id[t.sheet_id].platform == "mobile"]
        chapters = sorted({by_id[t.sheet_id].chapter for t in native})
        cross = len(chapters) > 1 and not occurrences[0].transparent
        cross_hashes += int(cross)
        cross_occurrences += len(native) if cross else 0
        counts = Counter(t.sheet_id for t in occurrences)
        canonical.append({"id": "tile/" + key, "exact_rgba_sha256": key,
            "meaning": "visible_pixel_equivalence_class_not_historical_identity",
            "relation": "exact_pixel", "confidence": "HIGH",
            "transparent": occurrences[0].transparent,
            "informative": occurrences[0].informative,
            "occurrences": [t.id for t in occurrences],
            "mobile_chapters": chapters,
            "mobile_match": "EXACT_MOBILE" if cross else "NO_OTHER_CHAPTER_EXACT",
            "duplicate_within_sheets": sorted(s for s, n in counts.items() if n > 1)})
    edges, disagreements = [], []
    if not inventory_only:
        # Same manually confirmed mc id establishes family seeds across palettes.
        manual_groups = defaultdict(list)
        for sheet in mobile:
            m = sheet.metadata.get("android_mapping", {})
            if m.get("manual_confirmed"):
                manual_groups[m["mc_id"]].append(sheet.id)
        for mc, members in sorted(manual_groups.items()):
            for a, b in zip(members, members[1:]):
                families.union(a, b)
                edges.append({"source": a, "destination": b, "relation": "manual_family_seed",
                    "mc_id": mc, "confidence": "HIGH", "score": None,
                    "evidence_types": ["manual_override"], "historical_descent": "not_established"})
        # Inverted index eliminates all image comparisons and empty/flat matches.
        postings = defaultdict(set)
        for s in mobile:
            for t in by_sheet[s.id]:
                if t.informative:
                    postings[t.exact].add(s.id)
        candidate_counts = Counter()
        for members in postings.values():
            for a, b in combinations(sorted(members), 2):
                if by_id[a].chapter != by_id[b].chapter:
                    candidate_counts[a, b] += 1
        for (a, b), count in sorted(candidate_counts.items()):
            if count < min_shared:
                continue
            relation = compare_sheets(by_sheet[a], by_sheet[b],
                                     min_shared=min_shared, min_coverage=min_coverage)
            if relation is None:
                continue
            edge = {"source": a, "destination": b, **relation}
            # Direction is explicitly source -> destination, never chronology.
            strong = relation["confidence"] == "HIGH"
            edge["used_for_family_grouping"] = strong and families.union(a, b)
            if strong and not edge["used_for_family_grouping"]:
                disagreements.append({"kind": "exact_content_vs_manual_families",
                    "source": a, "destination": b,
                    "action": "retained_manual_families_no_merge"})
            edges.append(edge)
    android_links = []
    android_ids = {s.id for s in sheets if s.platform == "android"}
    for sheet in mobile:
        mapping = sheet.metadata.get("android_mapping")
        if not mapping:
            continue
        target = f"android/mc/{mapping['mc_id']}/variant/{mapping['variant']}"
        link = {"source": sheet.id, "destination": target,
            "relation": "existing_android_family_correspondence",
            "confidence": mapping["confidence"], "score": None,
            "evidence_types": [mapping["evidence_type"]],
            "target_present": target in android_ids,
            "manual_confirmed": mapping["manual_confirmed"],
            "cell_identity_implied": False}
        android_links.append(link)
        if mapping["manual_statistical_disagreement"]:
            disagreements.append({"kind": "manual_vs_existing_statistics",
                "source": sheet.id, "manual": target,
                "automated": mapping["automated"], "action": "retained_manual_answer"})
    components = defaultdict(list)
    for sheet in mobile:
        components[families.find(sheet.id)].append(sheet.id)
    family_records = []
    for root, members in sorted(components.items()):
        member_set = set(members)
        links = [link for link in android_links if link["source"] in member_set]
        mc_candidates = sorted({by_id[s].metadata["android_mapping"]["mc_id"]
            for s in members if "android_mapping" in by_id[s].metadata
            and by_id[s].metadata["android_mapping"]["source"] != "numeric_fallback"})
        internal = [e for e in edges if e["source"] in member_set and e["destination"] in member_set]
        ambiguous = (len(mc_candidates) > 1 or any(e.get("ambiguous_hash_groups", 0)
                     for e in internal))
        # A connected candidate graph is not evidence of direct descent on every pair.
        family_records.append({"id": "family/" + root, "mobile_sheets": members,
            "chapters": sorted({by_id[s].chapter for s in members}),
            "android_candidates": mc_candidates,
            "android_sheets": sorted({link["destination"] for link in links}),
            "status": "review_required" if ambiguous else (
                "candidate_family" if len(members) > 1 else "unlinked_occurrence"),
            "historical_descent": "not_established", "ambiguous": ambiguous,
            "grouping": "manual_seeds_and_strong_exact_content_edges"})
    sheet_edges = [e for e in edges if "matches" in e]
    summary = {
        "mobile_chapters": len(corpus.chapters),
        "mobile_cpk_occurrences": len({(s.chapter, s.pack, s.entry) for s in mobile}),
        "mobile_palette_sheets": len(mobile),
        "android_variant_sheets": len(sheets) - len(mobile),
        "mobile_cell_occurrences": sum(len(by_sheet[s.id]) for s in mobile),
        "unique_mobile_visible_rgba_tiles": len({t.exact for s in mobile
            for t in by_sheet[s.id] if not t.transparent}),
        "exact_cross_chapter_hashes": cross_hashes,
        "exact_cross_chapter_occurrences": cross_occurrences,
        "reordered_unambiguous_pairs": sum(e["reordered_unambiguous_pairs"] for e in sheet_edges),
        "subset_superset_sheet_pairs": sum(e["relation"] in ("subset", "superset") for e in sheet_edges),
        "reordered_sheet_pairs": sum(e["relation"] == "reordered" for e in sheet_edges),
        "identical_sheet_pairs": sum(e["relation"] == "identical" for e in sheet_edges),
        "candidate_families": sum(len(f["mobile_sheets"]) > 1 for f in family_records),
        "ambiguous_families": sum(f["ambiguous"] for f in family_records),
        "android_family_links": len(android_links),
        "manual_android_family_links": sum(e["manual_confirmed"] for e in android_links),
        "manual_statistical_disagreements": sum(d["kind"] == "manual_vs_existing_statistics"
                                                   for d in disagreements),
        "mobile_map_headers": sum(m["platform"] == "mobile" for m in corpus.maps),
        "android_map_headers": sum(m["platform"] == "android" for m in corpus.maps),
        "warnings": len(corpus.warnings),
    }
    report = {"schema_version": SCHEMA_VERSION, "milestone": 1,
        "mode": "inventory" if inventory_only else "analyze",
        "methods": {"exact": "COMPLETE", "palette_independent": "NOT STARTED",
                    "fuzzy": "NOT_REQUESTED", "map_context": "NOT_REQUESTED"},
        "policy": {"min_informative_shared_hashes": min_shared,
            "partial_overlap_min_coverage": min_coverage,
            "transparent_rgb": "zeroed", "scale_normalization": "none_native_dimensions",
            "family_identity": "candidate_only_no_historical_descent_claim",
            "sheet_subset": "distinct_nontransparent_artwork_not_cell_multiplicity",
            "manual_precedence": True, "numeric_fallback_seeds_families": False},
        "summary": summary, "sources": sorted(corpus.sources, key=lambda s: s["path"]),
        "chapter_inventory": sorted(corpus.chapters, key=lambda c: c["chapter"]),
        "tileset_occurrences": [record(s) for s in sheets],
        "tile_occurrences": [record(t) for s in sheets for t in by_sheet[s.id]],
        "canonical_tiles": canonical, "canonical_families": family_records,
        "edges": edges, "android_family_links": android_links,
        "existing_evidence": corpus.manual_evidence, "disagreements": disagreements,
        "maps": sorted(corpus.maps, key=lambda m: m["id"]),
        "map_context_evidence": [], "palette_relationships": [],
        "reconstruction_provenance": {"status": "vocabulary_only_no_donor_plan",
            "grades": [p.value for p in Provenance]},
        "leave_one_out": {"status": "NOT_REQUESTED", "results": []},
        "warnings": sorted(corpus.warnings, key=lambda w: (w["source"], w["stage"], w["message"]))}
    return (add_palette_analysis(report, corpus, min_shared=min_shared,
                                 min_coverage=min_coverage, inventory_only=inventory_only)
            if palette_independent else report)
