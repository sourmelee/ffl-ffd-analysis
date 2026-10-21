"""Mobile-first, review-only redraw candidates above immutable native evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
import math

from PIL import Image

from . import SCHEMA_VERSION
from .fingerprints import fingerprint
from .fuzzy_descriptors import CandidateIndex, DESCRIPTOR_VERSION, DescriptorCache, similarity
from .fuzzy_evidence import Evidence, manual_seeds
from .leave_one_out import ANDROID_PROJECTION
from .model import record


@dataclass
class _Art:
    id: str
    platform: str
    exact: str
    topology: str
    tiles: list = field(default_factory=list)
    descriptor: object = None


def _crop(corpus, sheet, tile):
    image = corpus.images.get(sheet.id)
    if image is None or image.size != (sheet.width, sheet.height):
        return None
    x, y = tile.column*sheet.cell_width, tile.row*sheet.cell_height
    return image.crop((x, y, x+sheet.cell_width, y+sheet.cell_height))


def _mobile_catalog(corpus, sheets, cache):
    arts = {}
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        s = sheets[tile.sheet_id]
        if s.platform != "mobile" or not tile.informative:
            continue
        key = "mobile_art/"+tile.exact
        if key not in arts:
            arts[key] = _Art(key, "mobile", tile.exact, tile.topology)
        art = arts[key]
        art.tiles.append(tile)
        if art.descriptor is None and (s.cell_width, s.cell_height) == (16, 16):
            image = _crop(corpus, s, tile)
            if image is not None:
                art.descriptor = cache.get(tile.exact, image)
    return arts


def _android_catalog(corpus, sheets, cache):
    arts, projected = {}, {}
    for tile in sorted(corpus.tiles, key=lambda t: (t.sheet_id, t.cell)):
        s = sheets[tile.sheet_id]
        if s.platform != "android" or (s.cell_width, s.cell_height) != (32, 32):
            continue
        if tile.exact not in projected:
            image = _crop(corpus, s, tile)
            if image is None:
                continue
            image = image.resize((16, 16), Image.Resampling.NEAREST)
            fp = fingerprint(image)
            projected[tile.exact] = (fp, cache.get(fp["exact"], image) if fp["informative"] else None)
        fp, desc = projected[tile.exact]
        if not fp["informative"]:
            continue
        key = "android_projected_art/"+fp["exact"]
        if key not in arts:
            arts[key] = _Art(key, "android", fp["exact"], fp["topology"], descriptor=desc)
        arts[key].tiles.append(tile)
    return arts


def _candidate_id(query, destination):
    return "fuzzy_candidate/"+hashlib.sha256((query+"|"+destination).encode()).hexdigest()


def build_fuzzy_report(corpus, *, cache_dir=None, min_score=.94, max_candidates=8,
                       signature_radius=7, max_bucket=256, include_android=True):
    if (not math.isfinite(min_score) or not .8 <= min_score <= 1 or type(max_candidates) is not int
            or max_candidates < 1 or type(signature_radius) is not int or not 0 <= signature_radius <= 7
            or type(max_bucket) is not int or max_bucket < 1):
        raise ValueError("Invalid fuzzy thresholds: score .8..1, radius 0..7, positive candidate/posting limits")
    sheets = {s.id: s for s in corpus.sheets}
    if not any(s.platform == "mobile" for s in sheets.values()):
        raise ValueError("Fuzzy genealogy requires at least one native Mobile sheet")
    if any(not isinstance(s.chapter, str) or not s.chapter for s in sheets.values() if s.platform == "mobile"):
        raise ValueError("Native Mobile sheets need explicit source chapter identities")
    cache, evidence = DescriptorCache(cache_dir), Evidence(corpus)
    mobile = _mobile_catalog(corpus, sheets, cache)
    topology_chapters = defaultdict(set)
    for art in mobile.values():
        if art.topology:
            topology_chapters[art.topology].update(sheets[t.sheet_id].chapter for t in art.tiles)
    queries, prefiltered = [], Counter()
    for art in sorted(mobile.values(), key=lambda a: a.id):
        chapters = sorted({sheets[t.sheet_id].chapter for t in art.tiles})
        for chapter in chapters:
            if len(chapters) > 1:
                prefiltered["exact_other_mobile"] += 1
                continue
            if topology_chapters[art.topology] - {chapter}:
                prefiltered["palette_other_mobile"] += 1
                continue
            sources = [t.id for t in art.tiles if sheets[t.sheet_id].chapter == chapter]
            queries.append({"id": "fuzzy_query/"+chapter+"/"+art.exact,
                "chapter": chapter, "source_art": art.id, "source_occurrences": sources,
                "mobile_candidates": [], "android_candidates": [],
                "assessment": "UNRESOLVED_REVIEW_QUERY" if art.descriptor else "NO_SOURCE_DESCRIPTOR"})
    all_arts = dict(mobile)
    by_tile = {t.id: t for t in corpus.tiles}
    comparison_cache, candidates = {}, []
    min_alpha, tie_margin = .98, .01

    def compare(a, b):
        key = tuple(sorted((a.exact, b.exact)))
        if key not in comparison_cache:
            comparison_cache[key] = similarity(a.descriptor, b.descriptor)
        return comparison_cache[key]

    def search(query, catalog, index, *, android=False, exact_index=None, topology_index=None):
        source = mobile[query["source_art"]]
        tier = "android" if android else "mobile"
        diagnostics = {"retrieval": "not_assessed", "overflow_buckets": 0,
                       "qualifying_artwork_classes": 0, "omitted_artwork_classes": 0}
        if source.descriptor is None:
            query[tier+"_search"] = diagnostics
            return
        method = "FUZZY_ANDROID" if android else "FUZZY_MOBILE"
        if android and exact_index.get(source.exact):
            keys = exact_index[source.exact]
            method = "ANDROID_PROJECTED_EXACT"
            diagnostics["retrieval"] = "exact_hash"
        elif android and source.topology and topology_index.get(source.topology):
            keys = topology_index[source.topology]
            method = "ANDROID_PROJECTED_RECOLOUR"
            diagnostics["retrieval"] = "palette_topology_hash"
        else:
            keys, diagnostics = index.query(source.descriptor, signature_radius, max_bucket)
        scored = []
        source_tiles = [by_tile[t] for t in query["source_occurrences"]]
        for key in keys:
            dest = catalog[key]
            destinations = [t for t in dest.tiles if android or sheets[t.sheet_id].chapter != query["chapter"]]
            if not destinations or dest.descriptor is None:
                continue
            metrics = compare(source, dest)
            score = 1.0 if method.startswith("ANDROID_PROJECTED") else metrics["score"]
            if metrics["alpha_similarity"] < min_alpha or score < min_score:
                continue
            scored.append((score, key, metrics, destinations))
        scored.sort(key=lambda row: (-row[0], row[1]))
        omitted = max(0, len(scored)-max_candidates)
        diagnostics["qualifying_artwork_classes"] = len(scored)
        diagnostics["omitted_artwork_classes"] = omitted
        query[tier+"_search"] = diagnostics
        for score, key, metrics, destinations in scored[:max_candidates]:
            context = evidence.assess(source_tiles, destinations)
            tied = any(other != key and abs(score-value) <= tie_margin for value, other, *_ in scored)
            ambiguous = tied or bool(omitted)
            informative_context = ("manual_override" in context["support_types"] or
                                   context["shared_exact_drawing_support"] >= 4)
            confidence = ("MEDIUM" if score >= .98 and informative_context and not ambiguous
                          and not context["manual_conflict"] and not diagnostics.get("overflow_buckets") else "LOW")
            candidate = {"id": _candidate_id(query["id"], key), "source_query": query["id"],
                "destination_art": key, "destination_occurrences": sorted(t.id for t in destinations),
                "method": method, "score": score,
                "score_kind": "projected_equality" if method.startswith("ANDROID_PROJECTED") else "descriptor_similarity",
                "score_components": metrics, "confidence": confidence,
                "ambiguous_rank": ambiguous,
                "search_incomplete": bool(omitted or diagnostics.get("overflow_buckets")),
                "occurrence_identity": "AMBIGUOUS" if ambiguous or len(destinations) != 1 or len(source_tiles) != 1
                    else "unique_in_retrieved_candidates_only",
                "manual_assessment": context,
                "evidence_types": sorted(set(["fuzzy_visual" if method.startswith("FUZZY") else
                    "exact_projected_pixel" if method == "ANDROID_PROJECTED_EXACT" else "palette_shape"]
                    + context["support_types"])),
                "requires_review": True, "historical_identity_established": False,
                "used_for_family_grouping": False, "used_for_map_pairing": False,
                "used_for_leave_one_out": False, "exact_target_pixels_recovered": False,
                "candidate_material_origin": "ORIGINAL_ANDROID" if android else "GENUINE_MOBILE",
                "provenance_if_used": "ANDROID_DERIVED" if android else "UNKNOWN",
                "action": "retained_manual_answer_review_required" if context["manual_conflict"] else "review_only"}
            candidates.append(candidate)
            query[tier+"_candidates"].append(candidate["id"])

    # This pass completes before Android descriptors or candidates are built.
    mobile_index = CandidateIndex({k:a.descriptor for k,a in mobile.items() if a.descriptor})
    for query in queries:
        search(query, mobile, mobile_index)
    android = _android_catalog(corpus, sheets, cache) if include_android and queries else {}
    all_arts.update(android)
    android_index = CandidateIndex({k:a.descriptor for k,a in android.items() if a.descriptor})
    exact_index, topology_index = defaultdict(list), defaultdict(list)
    for key, art in sorted(android.items()):
        exact_index[art.exact].append(key)
        topology_index[art.topology].append(key)
    for query in queries:
        if include_android:
            search(query, android, android_index, android=True, exact_index=exact_index, topology_index=topology_index)
        else:
            query["android_search"] = {"retrieval": "disabled", "overflow_buckets": 0,
                "qualifying_artwork_classes": 0, "omitted_artwork_classes": 0}

    tile_art = {t.id: art for art in all_arts.values() for t in art.tiles}
    seed_validation = []
    for seed in manual_seeds(corpus):
        result = dict(seed)
        if seed["status"] == "ASSESSABLE":
            src = [tile_art[t] for t in seed["source_occurrences"] if t in tile_art]
            dst = tile_art.get(seed["destination_occurrence"])
            src = [a for a in src if a.descriptor]
            if not src or dst is None or dst.descriptor is None:
                result["visual_assessment"] = "UNAVAILABLE_DESCRIPTOR"
            else:
                scored = sorted(((compare(a,dst), a) for a in src), key=lambda row:(-row[0]["score"],row[1].id))
                metrics, best = scored[0]
                result["score_components"] = metrics
                result["visual_assessment"] = ("PROJECTED_EXACT" if best.exact == dst.exact else
                    "PALETTE_SHAPE" if best.topology == dst.topology else
                    "FUZZY_ABOVE_THRESHOLD" if metrics["score"] >= min_score and metrics["alpha_similarity"] >= min_alpha
                    else "BELOW_THRESHOLD_MANUAL_ANSWER_RETAINED")
        else:
            result["visual_assessment"] = "UNASSESSED_RECIPE"
        seed_validation.append(result)
    cache.flush()
    candidates.sort(key=lambda c: c["id"])
    used_tiles = {t for q in queries for t in q["source_occurrences"]}
    used_tiles.update(t for c in candidates for t in c["destination_occurrences"])
    used_arts = {q["source_art"] for q in queries} | {c["destination_art"] for c in candidates}
    used_tiles.update(t.id for k in used_arts for t in all_arts[k].tiles)
    used_tiles.update(t for s in seed_validation for t in s["source_occurrences"] if t in by_tile)
    used_tiles.update(s["destination_occurrence"] for s in seed_validation if s["destination_occurrence"] in by_tile)
    methods = Counter(c["method"] for c in candidates)
    return {"schema_version": SCHEMA_VERSION, "milestone": 5, "mode": "fuzzy",
        "methods": {"fuzzy": "COMPLETE_REVIEW_CANDIDATES", "map_context": "NOT_REQUESTED"},
        "policy": {"descriptor_version": DESCRIPTOR_VERSION, "min_score": min_score,
            "min_alpha_similarity": min_alpha, "signature_radius": signature_radius,
            "max_bucket": max_bucket, "max_candidates_per_query_tier": max_candidates,
            "tie_margin": tie_margin, "mobile_pass_before_android": True,
            "structural_score_weights": {"boundary_dice":.85,"alpha_similarity":.15},
            "visual_score_weights": {"luminance_similarity":.55,"gradient_similarity":.30,"alpha_similarity":.15},
            "informative_boundary_count_range": [8,432],
            "stronger_mobile_exact_and_palette_evidence_prefiltered": True,
            "android_projection": ANDROID_PROJECTION, "manual_precedence": True,
            "scores_are_probabilities": False, "historical_identity_established": False,
            "family_map_and_donor_graphs_unchanged": True, "retrieval_is_exhaustive": False},
        "summary": {"mobile_chapters": len({s.chapter for s in sheets.values() if s.platform == "mobile"}),
            "mobile_artwork_classes": len(mobile), "mobile_queries_prefiltered_exact": prefiltered["exact_other_mobile"],
            "mobile_classes_without_descriptors": sum(a.descriptor is None for a in mobile.values()),
            "android_sheets_without_runtime_images": sum(s.platform == "android" and s.id not in corpus.images for s in sheets.values()),
            "mobile_queries_prefiltered_palette": prefiltered["palette_other_mobile"],
            "unresolved_queries": len(queries), "queries_without_source_descriptor": sum(
                q["assessment"] == "NO_SOURCE_DESCRIPTOR" for q in queries),
            "mobile_fuzzy_candidates": methods["FUZZY_MOBILE"], "android_fuzzy_candidates": methods["FUZZY_ANDROID"],
            "android_projected_exact_candidates": methods["ANDROID_PROJECTED_EXACT"],
            "android_projected_recolour_candidates": methods["ANDROID_PROJECTED_RECOLOUR"],
            "ambiguous_candidates": sum(c["occurrence_identity"] == "AMBIGUOUS" for c in candidates),
            "manual_conflict_candidates": sum(c["manual_assessment"]["manual_conflict"] for c in candidates),
            "queries_with_posting_overflow": sum(any(q[t+"_search"]["overflow_buckets"] for t in ("mobile","android")) for q in queries),
            "queries_with_candidate_omissions": sum(any(q[t+"_search"]["omitted_artwork_classes"] for t in ("mobile","android")) for q in queries),
            "android_projected_artwork_classes": len(android), "scored_content_pairs": len(comparison_cache),
            "manual_seeds_assessed": sum(s["visual_assessment"] not in ("UNASSESSED_RECIPE","UNAVAILABLE_DESCRIPTOR") for s in seed_validation),
            "manual_seed_threshold_misses": sum(s["visual_assessment"] == "BELOW_THRESHOLD_MANUAL_ANSWER_RETAINED" for s in seed_validation)},
        "sources": sorted(corpus.sources, key=lambda s:s["path"]),
        "chapter_inventory": sorted(corpus.chapters, key=lambda c:c["chapter"]),
        "tileset_occurrences": [record(s) for s in sorted(sheets.values(), key=lambda s:s.id)],
        "tile_occurrences": [record(by_tile[t]) for t in sorted(used_tiles)],
        "artwork_classes": [{"id":a.id, "platform":a.platform, "analysis_exact":a.exact,
            "analysis_topology":a.topology, "analysis_transform": ANDROID_PROJECTION if a.platform == "android" else "native_16px",
            "occurrences": sorted(t.id for t in a.tiles),
            "descriptor": a.descriptor.summary() if a.descriptor else None}
            for a in sorted(all_arts.values(),key=lambda a:a.id) if a.id in used_arts],
        "unresolved_queries": queries, "fuzzy_candidates": candidates, "manual_seed_validation": seed_validation,
        "reconstruction_provenance": {"status":"review_evidence_only_no_recovery_counts_or_donor_plan",
            "fuzzy_mobile_revision_is_not_exact_recovery": True, "android_pixels_remain_android_derived": True},
        "warnings": sorted(corpus.warnings, key=lambda w:(w["source"],w["stage"],w["message"]))}
