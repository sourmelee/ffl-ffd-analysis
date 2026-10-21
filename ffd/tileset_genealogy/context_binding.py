"""Bind a saved fuzzy review graph to freshly inventoried native evidence.

This validates identities and review-only boundaries, not fuzzy scores. A saved
candidate is never allowed to select a map or become a reconstruction decision.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict

from PIL import Image

from .fingerprints import fingerprint
from .fuzzy_descriptors import DESCRIPTOR_VERSION
from .fuzzy_evidence import Evidence
from .leave_one_out import ANDROID_PROJECTION
from .model import record


_SOURCE_ROLES = ("mobile", "android", "existing_evidence")


def _normal(value):
    """Use the report's JSON representation, including tuple-to-list conversion."""
    try:
        return json.loads(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False))
    except (ValueError, TypeError) as exc:
        raise ValueError("Report binding requires finite JSON evidence") from exc


def _records(value, label):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(label + " must be a list of records")
    return value


def _index(value, label):
    result = {}
    for item in _records(value, label):
        key = item.get("id")
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(label + " requires unique nonempty string IDs")
        result[key] = item
    return result


def _references(value, index, label, *, nonempty=True):
    if (not isinstance(value, list) or (nonempty and not value)
            or any(not isinstance(key, str) or key not in index for key in value)
            or len(set(value)) != len(value)):
        raise ValueError(label + " contains missing, duplicate or invalid references")
    return value


def _lookup(index, key, label):
    if not isinstance(key, str) or key not in index:
        raise ValueError(label + " is not an existing string identity")
    return index[key]


def _sha(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def _sources(corpus, report, sheets):
    current = _records(_normal(corpus.sources), "Current sources")
    saved = _records(report.get("sources"), "Saved sources")
    if any(not isinstance(item.get("role"), str) for item in current + saved):
        raise ValueError("Source records require explicit string roles")
    current = [item for item in current if item.get("role") in _SOURCE_ROLES]
    saved = [item for item in saved if item.get("role") in _SOURCE_ROLES]
    key = lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False)
    if sorted(map(key, current)) != sorted(map(key, saved)):
        raise ValueError("Saved fuzzy source artifacts/evidence differ from the current corpus")
    if len(set(map(key, current))) != len(current):
        raise ValueError("Duplicate source artifact records cannot establish independent evidence")
    if not current:
        return 0, "synthetic_native_occurrences_only"
    for source in current:
        if not isinstance(source.get("path"), str) or not source["path"]:
            raise ValueError("Bound source artifact needs its actual path identity")
        if source.get("kind") == "file":
            if not _sha(source.get("sha256")):
                raise ValueError("Bound source file needs an exact SHA-256")
        elif source.get("kind") != "directory" or source["role"] != "android":
            raise ValueError("Unsupported bound source artifact kind")
    for sheet in sheets.values():
        matches = [source for source in current
                   if source["role"] == sheet["platform"]
                   and source["path"] == sheet["source"]
                   and (sheet["platform"] != "mobile"
                        or source.get("chapter") == sheet["chapter"])]
        if len(matches) != 1:
            raise ValueError("Native sheet lacks one unambiguous bound source artifact: " + sheet["id"])
        metadata = sheet["metadata"]
        digest = metadata.get("chunk_sha256" if sheet["platform"] == "mobile"
                              else "source_sha256")
        if not _sha(digest):
            raise ValueError("Native sheet lacks its consumed source-blob SHA-256: " + sheet["id"])
    return len(current), "artifact_and_native_occurrences"


def validate_fuzzy_report(corpus, report) -> dict:
    """Reject stale or malformed review graphs before map-coordinate assessment.

    Full source/sheet records must agree. Reports may contain a subset of the
    corpus's native tile records, but every referenced occurrence is bound. The
    Android analysis transform is recomputed from current original native crops;
    similarities, ranking and descriptor summaries remain saved review metadata.
    """
    report = _normal(report)
    if (not isinstance(report, dict) or report.get("mode") != "fuzzy"
            or type(report.get("schema_version")) is not int
            or report["schema_version"] not in (5, 6)
            or type(report.get("milestone")) is not int or report["milestone"] != 5):
        raise ValueError("Expected a schema 5/6 milestone-5 fuzzy review report")
    policy = report.get("policy")
    if (not isinstance(policy, dict)
            or policy.get("descriptor_version") != DESCRIPTOR_VERSION
            or policy.get("android_projection") != ANDROID_PROJECTION):
        raise ValueError("Saved fuzzy normalization/descriptor version is unsupported")
    sheets = _index([_normal(record(sheet)) for sheet in corpus.sheets], "Current sheets")
    saved_sheets = _index(report.get("tileset_occurrences"), "Saved sheets")
    if saved_sheets != sheets:
        raise ValueError("Saved fuzzy sheets/native metadata differ from the current corpus")
    source_count, binding = _sources(corpus, report, sheets)
    current_tiles = _index([_normal(record(tile)) for tile in corpus.tiles], "Current tiles")
    native_tiles = {tile.id: tile for tile in corpus.tiles}
    evidence = Evidence(corpus)
    tiles = _index(report.get("tile_occurrences"), "Saved tiles")
    for key, tile in tiles.items():
        if key not in current_tiles or tile != current_tiles[key]:
            raise ValueError("Saved native tile differs from the current corpus: " + key)
        sheet = sheets.get(tile.get("sheet_id"))
        if sheet is None:
            raise ValueError("Native tile references an unknown sheet: " + key)
        cell, col, row = tile.get("cell"), tile.get("column"), tile.get("row")
        if (any(type(v) is not int or v < 0 for v in (cell, col, row))
                or key != sheet["id"] + "/cell/" + str(cell)
                or col != cell % (sheet["width"] // sheet["cell_width"])
                or row != cell // (sheet["width"] // sheet["cell_width"])
                or (col+1)*sheet["cell_width"] > sheet["width"]
                or (row+1)*sheet["cell_height"] > sheet["height"]):
            raise ValueError("Malformed native cell identity: " + key)
    arts = _index(report.get("artwork_classes"), "Artwork classes")
    projected_by_native = {}

    def project_android(tile, sheet, *, verify_native=False):
        """Cache the analysis fingerprint by trusted native inventory content.

        Reported occurrences verify their actual native crop individually. The
        completeness scan verifies one crop per remaining native exact drawing;
        repeated cells/variants cannot inflate projection work or lose members.
        """
        native = tile["exact"]
        if native in projected_by_native and not verify_native:
            return projected_by_native[native]
        image = corpus.images.get(sheet["id"])
        if image is None or image.size != (sheet["width"], sheet["height"]):
            raise ValueError("Current original Android runtime image is required: " + sheet["id"])
        x, y = tile["column"]*32, tile["row"]*32
        crop = image.crop((x, y, x+32, y+32))
        if fingerprint(crop)["exact"] != native:
            raise ValueError("Current Android crop disagrees with its native fingerprint: " + tile["id"])
        if native not in projected_by_native:
            fp = fingerprint(crop.resize((16, 16), Image.Resampling.NEAREST))
            projected_by_native[native] = {key: fp[key] for key in
                                           ("exact", "topology", "informative")}
        return projected_by_native[native]

    mobile_members = defaultdict(set)
    for tile in current_tiles.values():
        if sheets[tile["sheet_id"]]["platform"] == "mobile" and tile["informative"]:
            mobile_members[tile["exact"]].add(tile["id"])
    for key, art in arts.items():
        platform = art.get("platform")
        if platform not in ("mobile", "android") or not _sha(art.get("analysis_exact")):
            raise ValueError("Artwork class lacks its platform/content identity")
        prefix = "mobile_art/" if platform == "mobile" else "android_projected_art/"
        transform = "native_16px" if platform == "mobile" else ANDROID_PROJECTION
        if key != prefix + art["analysis_exact"] or art.get("analysis_transform") != transform:
            raise ValueError("Artwork class has an invalid content key/normalization: " + key)
        members = _references(art.get("occurrences"), tiles, "Artwork class")
        if platform == "mobile" and set(members) != mobile_members[art["analysis_exact"]]:
            raise ValueError("Mobile artwork class omits or adds native alternatives: " + key)
        for tid in members:
            tile, sheet = tiles[tid], sheets[tiles[tid]["sheet_id"]]
            if sheet["platform"] != platform or not tile["informative"]:
                raise ValueError("Artwork class contains an incompatible native occurrence: " + tid)
            if platform == "mobile":
                exact, topology = tile["exact"], tile["topology"]
            else:
                if (sheet["cell_width"], sheet["cell_height"]) != (32, 32):
                    raise ValueError("Android analysis requires original 32px native cells")
                fp = project_android(tile, sheet, verify_native=True)
                exact, topology = fp["exact"], fp["topology"]
                if not fp["informative"]:
                    raise ValueError("Android analysis artwork is uninformative: " + tid)
            if (exact, topology) != (art["analysis_exact"], art.get("analysis_topology")):
                raise ValueError("Artwork analysis fingerprint is stale: " + tid)
    android_arts = [art for art in arts.values() if art["platform"] == "android"]
    if android_arts:
        target_hashes = {art["analysis_exact"] for art in android_arts}
        members = defaultdict(set)
        for tile in current_tiles.values():
            sheet = sheets[tile["sheet_id"]]
            if sheet["platform"] != "android" or (sheet["cell_width"], sheet["cell_height"]) != (32, 32):
                continue
            fp = project_android(tile, sheet)
            if fp["informative"] and fp["exact"] in target_hashes:
                members[fp["exact"]].add(tile["id"])
        for art in android_arts:
            if set(art["occurrences"]) != members[art["analysis_exact"]]:
                raise ValueError("Android artwork class omits or adds projected-equal native alternatives: " + art["id"])
    queries = _index(report.get("unresolved_queries"), "Fuzzy queries")
    candidates = _index(report.get("fuzzy_candidates"), "Fuzzy candidates")
    query_links = {}
    for key, query in queries.items():
        art = _lookup(arts, query.get("source_art"), "Fuzzy query source artwork")
        chapter = query.get("chapter")
        if art is None or art["platform"] != "mobile" or not isinstance(chapter, str) or not chapter:
            raise ValueError("Fuzzy query requires an existing native Mobile source class")
        if key != "fuzzy_query/" + chapter + "/" + art["analysis_exact"]:
            raise ValueError("Fuzzy query content/chapter identity is invalid")
        members = _references(query.get("source_occurrences"), tiles, "Fuzzy query sources")
        expected = {tid for tid in art["occurrences"] if sheets[tiles[tid]["sheet_id"]]["chapter"] == chapter}
        if set(members) != expected:
            raise ValueError("Fuzzy query source alternatives do not match its chapter/artwork")
        for platform in ("mobile", "android"):
            linked = _references(query.get(platform + "_candidates"), candidates,
                                 "Fuzzy query candidate links", nonempty=False)
            for cid in linked:
                if cid in query_links:
                    raise ValueError("Fuzzy candidate is linked by multiple query tiers")
                query_links[cid] = key, platform
    for key, candidate in candidates.items():
        query = _lookup(queries, candidate.get("source_query"), "Fuzzy candidate query")
        art = _lookup(arts, candidate.get("destination_art"), "Fuzzy candidate destination artwork")
        if query is None or art is None:
            raise ValueError("Fuzzy candidate has an unresolved query/artwork reference")
        expected_id = "fuzzy_candidate/" + hashlib.sha256(
            (query["id"] + "|" + art["id"]).encode()).hexdigest()
        if key != expected_id or query_links.get(key) != (query["id"], art["platform"]):
            raise ValueError("Fuzzy candidate identity/query tier is invalid")
        members = _references(candidate.get("destination_occurrences"), tiles,
                              "Fuzzy candidate destinations")
        expected = {tid for tid in art["occurrences"] if art["platform"] == "android"
                    or sheets[tiles[tid]["sheet_id"]]["chapter"] != query["chapter"]}
        if set(members) != expected:
            raise ValueError("Fuzzy candidate destination alternatives disagree with its artwork/tier")
        score = candidate.get("score")
        if (type(score) not in (int, float) or not 0 <= score <= 1 or not math.isfinite(score)):
            raise ValueError("Fuzzy candidate score must be a finite similarity in 0..1")
        if candidate.get("confidence") not in ("LOW", "MEDIUM"):
            raise ValueError("Fuzzy candidate confidence must remain LOW or MEDIUM")
        if any(type(candidate.get(field)) is not bool for field in ("ambiguous_rank", "search_incomplete")):
            raise ValueError("Fuzzy ambiguity/retrieval flags must be literal booleans")
        identity = candidate.get("occurrence_identity")
        if (identity not in ("AMBIGUOUS", "unique_in_retrieved_candidates_only")
                or ((candidate["ambiguous_rank"] or len(query["source_occurrences"]) != 1
                     or len(members) != 1) and identity != "AMBIGUOUS")):
            raise ValueError("Fuzzy candidate occurrence ambiguity cannot be suppressed")
        manual = _normal(evidence.assess(
            [native_tiles[tid] for tid in query["source_occurrences"]],
            [native_tiles[tid] for tid in members]))
        if candidate.get("manual_assessment") != manual:
            raise ValueError("Saved fuzzy manual assessment differs from current native/manual evidence")
        action = "retained_manual_answer_review_required" if manual["manual_conflict"] else "review_only"
        if candidate.get("action") != action or (manual["manual_conflict"] and candidate["confidence"] != "LOW"):
            raise ValueError("Fuzzy candidate must retain manual-conflict action and LOW confidence")
        for field in ("used_for_family_grouping", "used_for_map_pairing", "used_for_leave_one_out",
                      "historical_identity_established", "exact_target_pixels_recovered"):
            if candidate.get(field) is not False:
                raise ValueError("Fuzzy candidate violates review-only boundary: " + field)
        if candidate.get("requires_review") is not True:
            raise ValueError("Fuzzy candidates must retain required review")
        android = art["platform"] == "android"
        methods = ("FUZZY_ANDROID", "ANDROID_PROJECTED_EXACT", "ANDROID_PROJECTED_RECOLOUR") if android else ("FUZZY_MOBILE",)
        if (candidate.get("method") not in methods
                or candidate.get("provenance_if_used") != ("ANDROID_DERIVED" if android else "UNKNOWN")
                or candidate.get("candidate_material_origin") != ("ORIGINAL_ANDROID" if android else "GENUINE_MOBILE")):
            raise ValueError("Fuzzy candidate tier/method/material provenance is invalid")
    return {"bound_sources": source_count, "bound_sheets": len(sheets), "bound_tiles": len(tiles),
            "bound_candidates": len(candidates), "source_binding": binding}
