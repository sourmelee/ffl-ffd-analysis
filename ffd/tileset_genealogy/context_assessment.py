"""One-way assessment of saved fuzzy proposals against independent map reviews.

Unconfirmed layouts produce review material only. Neither visual candidates nor
their coordinate observations can select or promote a map identity.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json

from . import SCHEMA_VERSION
from .context_binding import validate_fuzzy_report
from .map_context import _explicit_pairs, _Tiles, build_map_context_report
from .model import record

CONFIRMED = "INDEPENDENT_CONFIRMED"
UNCONFIRMED = "UNCONFIRMED_REVIEW"
IDENTITY_BASES = {"manual_map_review", "event_or_story_review", "external_reference"}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def _independent_pairs(corpus, manifest):
    # Reuse current map identity/layer/hash validation without changing the older
    # command's less strict manifest contract.
    confirmed, _ = _explicit_pairs(manifest, corpus.map_data)
    records = {(r["mobile"], r["android"]): r for r in (manifest or {}).get("pairs", [])}
    result = []
    for a, b, layers, evidence in confirmed:
        row = records[a.id, b.id]
        if (row.get("independent_of_tile_matching") is not True
                or not isinstance(row.get("identity_basis"), str)
                or row.get("identity_basis") not in IDENTITY_BASES
                or not isinstance(row.get("review_reference"), str) or not row["review_reference"].strip()):
            raise ValueError("Independent map confirmation requires an identity basis, review reference and independent_of_tile_matching=true")
        for name, m in (("mobile_sha256", a), ("android_sha256", b)):
            value = row.get(name)
            if (not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
                    or value != m.raw_sha256):
                raise ValueError("Independent map confirmations require exact current map hashes: "+name)
        result.append({"id": "map_pair/"+hashlib.sha256((a.id+"|"+b.id).encode()).hexdigest(),
            "mobile":a.id, "android":b.id, "layers":sorted(layers), "status":"INDEPENDENTLY_CONFIRMED",
            "mobile_sha256":a.raw_sha256, "android_sha256":b.raw_sha256,
            "evidence":evidence, "identity_basis":row["identity_basis"],
            "review_reference":row["review_reference"], "independent_of_tile_matching":True,
            "independence_is_reviewer_attestation":True})
    return result


def build_context_assessment(corpus, fuzzy_report, manifest=None, *, include_unconfirmed=True):
    binding = validate_fuzzy_report(corpus, fuzzy_report)
    confirmed = _independent_pairs(corpus, manifest)
    confirmed_ids = {p["id"] for p in confirmed}
    proposals = []
    platforms = {m.platform for m in corpus.map_data.values()}
    if include_unconfirmed and {"mobile", "android"} <= platforms:
        # This unchanged method receives no fuzzy proposals or independent result.
        base = build_map_context_report(corpus)
        for pair in base["map_pair_candidates"]:
            if pair["id"] in confirmed_ids:
                continue
            a, b = corpus.map_data[pair["mobile"]], corpus.map_data[pair["android"]]
            proposals.append({"id":pair["id"], "mobile":a.id, "android":b.id, "layers":pair["layers"],
                "mobile_sha256":a.raw_sha256, "android_sha256":b.raw_sha256,
                "original_layout_status":pair["status"], "layout_metrics":pair["metrics"],
                "confirmed":False, "independent_of_tile_matching":False,
                "identity_basis":"", "review_reference":"", "evidence":"",
                "matching_fuzzy_candidates":0})
    queries = {q["id"]:q for q in fuzzy_report["unresolved_queries"]}
    candidates = fuzzy_report["fuzzy_candidates"]
    sheets = {s.id:s for s in corpus.sheets}
    tiles = {t.id:t for t in corpus.tiles}
    source_candidates, destination_candidates = defaultdict(set), defaultdict(set)
    android_candidates = set()
    for candidate in candidates:
        if all(sheets[tiles[t].sheet_id].platform == "android" for t in candidate["destination_occurrences"]):
            android_candidates.add(candidate["id"])
            for tid in queries[candidate["source_query"]]["source_occurrences"]:
                source_candidates[tid].add(candidate["id"])
            for tid in candidate["destination_occurrences"]:
                destination_candidates[tid].add(candidate["id"])
    resolver, ref_cache = _Tiles(corpus), {}
    groups, diagnostics, unresolvable_sources = {}, [], set()
    mobile_artifacts = {s["chapter"]:s.get("sha256") or s.get("path") for s in corpus.sources
                        if s.get("role") == "mobile"}

    def ref(m, word):
        key = m.id, word
        if key not in ref_cache:
            ref_cache[key] = resolver.ref(m, word)
        return ref_cache[key]

    def verified_static(m, cell):
        count = m.slots[cell["slot"]].get("attribute_cell_count")
        return (cell["static"] and type(count) is int and 0 <= cell["tile"].cell < count)

    def neighbours(a, b, left, right, position, tested):
        x, y = position % a.width, position // a.width
        drawings = set()
        own = tested.topology or tested.exact
        for nx, ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            if not (0 <= nx < a.width and 0 <= ny < a.height):
                continue
            i = ny*a.width+nx
            src, dst = ref(a,a.layers[left][i]), ref(b,b.layers[right][i])
            if (src and dst and verified_static(a,src) and verified_static(b,dst)
                    and (src["tile"].topology or src["tile"].exact) != own and resolver.witness(src,dst)):
                drawings.add(src["tile"].topology or src["tile"].exact)
        return len(drawings)

    def scan(pair, basis):
        a, b = corpus.map_data[pair["mobile"]], corpus.map_data[pair["android"]]
        invalid = wanted_invalid = 0
        for left, right in sorted(pair["layers"]):
            for i, (sw,dw) in enumerate(zip(a.layers[left],b.layers[right])):
                src, dst = ref(a,sw), ref(b,dw)
                if not src or not dst:
                    invalid += 1
                    if src and src["tile"].id in source_candidates:
                        wanted_invalid += 1
                        if basis == CONFIRMED:
                            unresolvable_sources.add(src["tile"].id)
                    continue
                sid, did = src["tile"].id, dst["tile"].id
                if sid not in source_candidates:
                    continue
                matching = source_candidates[sid] & destination_candidates[did]
                if basis == UNCONFIRMED and not matching:
                    continue
                static = bool(verified_static(a,src) and verified_static(b,dst))
                key = basis, static, sid, did
                if key not in groups:
                    groups[key] = {"id":"context_observation/"+_digest(key), "source":sid,"destination":did,
                        "basis":basis,"static":static,"raw_coordinate_count":0,"map_pairs":set(),
                        "manual_evidence":resolver.manual(src,dst), "_seen":set(),"_samples":[],
                        "_map_sources":set(), "_neighbours":{}, "matching_fuzzy_candidates":set()}
                group = groups[key]
                group["raw_coordinate_count"] += 1
                group["map_pairs"].add(pair["id"])
                group["matching_fuzzy_candidates"].update(matching)
                artifact = mobile_artifacts.get(a.chapter) or "synthetic_chapter/"+str(a.chapter)
                map_source = (artifact,a.raw_sha256,b.raw_sha256,left,right)
                token = map_source+(i%a.width,i//a.width)
                if token in group["_seen"]:
                    continue
                group["_seen"].add(token)
                group["_map_sources"].add(map_source)
                count = neighbours(a,b,left,right,i,src["tile"]) if basis == CONFIRMED and static else 0
                group["_neighbours"][token] = count
                if len(group["_samples"]) < 8:
                    group["_samples"].append({"map_pair":pair["id"],"mobile_layer":left,"android_layer":right,
                        "x":i%a.width,"y":i//a.width,"mobile_slot":src["slot"],"android_slot":dst["slot"],
                        "android_header_requested_variant":b.slots[dst["slot"]]["variant"],
                        "android_resolved_variant":dst["sheet"].variant,
                        "independent_neighbour_drawings":count})
        diagnostics.append({"map_pair":pair["id"],"basis":basis,"unresolved_reference_positions":invalid,
                            "unresolved_candidate_positions":wanted_invalid})
    for pair in sorted(confirmed,key=lambda p:p["id"]):
        scan(pair,CONFIRMED)
    for pair in sorted(proposals,key=lambda p:p["id"]):
        scan(pair,UNCONFIRMED)
    observations = []
    by_source = defaultdict(list)
    review_matches = defaultdict(set)
    for key, group in sorted(groups.items()):
        unique = group.pop("_seen")
        group["unique_coordinate_count"] = len(unique)
        group["coordinate_sha256"] = _digest(sorted(unique))
        group["distinct_hashed_map_pairs"] = len(group.pop("_map_sources"))
        counts = list(group.pop("_neighbours").values())
        group["positions_with_two_independent_neighbour_drawings"] = sum(n >= 2 for n in counts)
        group["maximum_independent_neighbour_drawings"] = max(counts,default=0)
        group["samples"] = group.pop("_samples")
        group["map_pairs"] = sorted(group["map_pairs"])
        group["matching_fuzzy_candidates"] = sorted(group["matching_fuzzy_candidates"])
        group["confidence"] = "HIGH" if group["basis"] == CONFIRMED and group["static"] else "LOW"
        group["confidence_meaning"] = "placement_observation_not_historical_tile_identity"
        group["requires_review"] = True
        group["historical_identity_established"] = False
        observations.append(group)
        by_source[group["source"]].append(group)
        if group["basis"] == UNCONFIRMED:
            for pid in group["map_pairs"]:
                review_matches[pid].update(group["matching_fuzzy_candidates"])
    for pair in proposals:
        pair["matching_fuzzy_candidates"] = len(review_matches[pair["id"]])
    confirmed_chapters = {corpus.map_data[p["mobile"]].chapter for p in confirmed}
    assessments = []
    for candidate in sorted(candidates,key=lambda c:c["id"]):
        query = queries[candidate["source_query"]]
        source_ids, destination_ids = set(query["source_occurrences"]), set(candidate["destination_occurrences"])
        support, alternatives, unverified, unconfirmed, observed_sources = [],[],[],[],set()
        for sid in sorted(source_ids):
            for obs in by_source[sid]:
                matches = obs["destination"] in destination_ids
                if obs["basis"] == UNCONFIRMED:
                    if matches:
                        unconfirmed.append(obs["id"])
                elif candidate["id"] in android_candidates:
                    observed_sources.add(sid)
                    if not obs["static"]:
                        unverified.append(obs["id"])
                    elif matches:
                        support.append(obs["id"])
                    else:
                        alternatives.append(obs["id"])
        if candidate["id"] not in android_candidates:
            status = "NOT_ASSESSED_MOBILE_TO_MOBILE"
        elif query["chapter"] not in confirmed_chapters:
            status = "NO_INDEPENDENT_MAP_EVIDENCE"
        elif support:
            status = "MIXED_COORDINATE_OBSERVATIONS" if alternatives else "COORDINATE_SUPPORTED_MEMBER_PAIRS"
        elif alternatives:
            status = "OBSERVED_ALTERNATIVE_AT_COORDINATES"
        elif unverified:
            status = "UNVERIFIED_BASE_CELL_OBSERVATIONS_ONLY"
        else:
            status = "UNOBSERVED_IN_CONFIRMED_MAPS"
        assessments.append({"source_candidate":candidate["id"],"source_query":query["id"],
            "method":candidate["method"],"status":status,
            "source_occurrences":sorted(source_ids),"destination_occurrences":sorted(destination_ids),
            "confirmed_support":sorted(set(support)),"confirmed_alternatives":sorted(set(alternatives)),
            "confirmed_unverified":sorted(set(unverified)),"unconfirmed_matches":sorted(set(unconfirmed)),
            "unobserved_source_occurrences":sorted(source_ids-observed_sources),
            "source_occurrences_with_unresolvable_placements":sorted(source_ids & unresolvable_sources),
            "candidate_confidence":candidate["confidence"],"candidate_score":candidate["score"],
            "ambiguous_rank":candidate["ambiguous_rank"],"search_incomplete":candidate["search_incomplete"],
            "occurrence_identity":candidate["occurrence_identity"],"manual_assessment":candidate["manual_assessment"],
            "provenance_if_used":candidate["provenance_if_used"],"requires_review":True,
            "historical_identity_established":False,"used_for_family_grouping":False,
            "used_for_map_pairing":False,"used_for_leave_one_out":False,"exact_target_pixels_recovered":False})
    statuses = Counter(a["status"] for a in assessments)
    output_tiles = {t["id"]:t for t in fuzzy_report["tile_occurrences"]}
    for observation in observations:
        for key in ("source","destination"):
            output_tiles[observation[key]] = record(tiles[observation[key]])
    return {"schema_version":SCHEMA_VERSION,"milestone":6,"mode":"assess-context",
        "summary":{"fuzzy_candidates":len(candidates),"independent_confirmed_map_pairs":len(confirmed),
            "map_review_proposals":len(proposals),"occurrence_observation_groups":len(observations),
            "confirmed_static_support_candidates":sum(bool(a["confirmed_support"]) for a in assessments),
            "confirmed_alternative_candidates":sum(bool(a["confirmed_alternatives"]) for a in assessments),
            "candidates_with_unconfirmed_matches":sum(bool(a["unconfirmed_matches"]) for a in assessments),
            "manual_conflict_candidates_preserved":sum(a["manual_assessment"]["manual_conflict"] for a in assessments),
            "status_counts":dict(sorted(statuses.items())),"new_historical_identity_or_recovery_claims":0},
        "policy":{"independent_confirmations_only":True,"exact_map_hashes_required":True,
            "unconfirmed_layout_review_requested":bool(include_unconfirmed),
            "independence_is_reviewer_attestation":True,"fuzzy_never_promotes_map_identity":True,
            "automatic_map_candidates_are_review_only":True,"unknown_or_animated_cells_cannot_support":True,
            "occurrence_specific_support_not_class_wide":True,"absent_is_unobserved_not_rejected":True,
            "alternatives_are_local_not_global_rejection":True,"original_ambiguity_and_manual_answers_preserved":True,
            "coordinate_sample_limit":8,"alias_and_duplicate_coordinates_deduplicated":True,
            "mobile_to_mobile_triangulation":"not_assessed","family_map_and_donor_graphs_unchanged":True},
        "fuzzy_source_binding":binding,"fuzzy_policy":fuzzy_report["policy"],
        "sources":sorted(corpus.sources,key=lambda s:s["path"]),
        "tileset_occurrences":sorted(fuzzy_report["tileset_occurrences"],key=lambda s:s["id"]),
        "tile_occurrences":[output_tiles[t] for t in sorted(output_tiles)],
        "map_inventory":[m.metadata() for m in sorted(corpus.map_data.values(),key=lambda m:m.id)],
        "confirmed_map_pairs":sorted(confirmed,key=lambda p:p["id"]),
        "map_review_proposals":sorted(proposals,key=lambda p:p["id"]),
        "map_pair_diagnostics":sorted(diagnostics,key=lambda d:(d["basis"],d["map_pair"])),
        "occurrence_observations":observations,"candidate_assessments":assessments,
        "methods":{"context_assessment":"COMPLETE_REVIEW_ONLY","map_identity_inference":"UNCHANGED"},
        "reconstruction_provenance":{"status":"unchanged_no_recovery_or_donor_plan"},
        "warnings":sorted(corpus.warnings,key=lambda w:(w["source"],w["stage"],w["message"]))}
