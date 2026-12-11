"""Rank read-only composite evidence for Mobile sheets without a known match."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
from pathlib import Path

from PIL import Image

from .core import SCHEMA, digest, fingerprints, identity
from .inventory import load_source
from .mask_review import footprint, load_sheet, previews

RANKING_SCHEMA = "fforacle.character_workshop.reconstruction/1"
REVIEW_SCHEMA = "fforacle.character_workshop.review/1"


def catalog_coverage(report, catalog):
    """Collect enabled character recipe references whose Android target exists.

    The catalog names source slots, not hashes. This is coverage by reference,
    separate from an exact pixel match or verification of a conversion.
    """
    from ..ports.model import PortSet, target_stem
    from ..ports.session import slot_label
    from ..tilesets.matching import chapter_key

    android = {Path(a["provenance"]["member"]).stem for a in report["assets"]
               if a["provenance"]["platform"] == "android" and a["provenance"]["namespace"] == "original"}
    by_source = defaultdict(set)
    if catalog is None:
        return by_source, None
    blob = Path(catalog).read_bytes()
    portset = PortSet.from_json(json.loads(blob))
    for item in portset.items:
        source = item.source
        if (item.kind == "character" and item.enabled and source.get("pack") == "chpk.dat"
                and "slot" in source and "entry" in source and target_stem(item) in android):
            slot = chapter_key(slot_label(source["slot"])).casefold()
            by_source[slot, int(source["entry"]), int(source.get("palette", 0))].add(item.id)
    evidence = {}
    for asset in report["assets"]:
        prov = asset["provenance"]
        if prov["platform"] == "mobile" and prov["namespace"] == "original" and prov["member"] == "chpk.dat":
            slot = chapter_key(slot_label(Path(prov["source"]).stem)).casefold()
            if matches := by_source.get((slot, prov["entry"], prov["palette"])):
                evidence[asset["id"]] = sorted(matches)
    return evidence, digest(blob)


def mask_review_index(report, report_hash, reviews):
    candidates = {c["id"]: c for a in report["assets"] for c in a["candidates"]}
    decisions, events, rejected = defaultdict(set), defaultdict(set), Counter()
    for review in reviews:
        if not isinstance(review, dict) or review.get("schema") != REVIEW_SCHEMA:
            rejected["unsupported_review"] += 1
            continue
        key = review.get("candidate_id")
        candidate = candidates.get(key) if isinstance(key, str) else None
        if (not candidate or review.get("report_sha256") != report_hash
                or review.get("candidate_sha256") != identity(candidate)):
            rejected["stale_or_missing_candidate"] += 1
            continue
        decision = review.get("decision")
        if (decision not in ("accept", "reject", "needs_changes")
                or not all(isinstance(review.get(k), str) and review[k].strip() for k in ("reviewer", "note"))
                or review.get("promotes_recipe") is not False):
            rejected["invalid_decision"] += 1
            continue
        decisions[key].add(decision)
        events[key].add(identity(review))
    rejected["conflicting_masks"] = sum(len(values) > 1 for values in decisions.values())
    states = {key: next(iter(values)) if len(values) == 1 else "conflict"
              for key, values in decisions.items()}
    return states, {key: sorted(events[key]) for key in states if states[key] == "accept"}, dict(rejected)


def original_sheets(report, platform):
    return [asset for asset in report["assets"] if asset["provenance"]["namespace"] == "original"
            and asset["provenance"]["platform"] == platform]


def exact_sheet_index(android):
    index = defaultdict(list)
    for asset in android:
        index[asset["fingerprints"]["exact"]].append(asset["id"])
    return index


def _placement(mask):
    sx, sy, _, _ = mask["frame_rect"]
    return frozenset((sx+x+i, sy+y) for y, x, count in mask["mask_runs"] for i in range(count))


def _mask_pixels(sheet, mask):
    _, _, pixels = previews(sheet, mask)
    pixels = pixels.crop(tuple(mask["bounds"]))
    if (fingerprints(pixels) != mask["fingerprints"]
            or sum(a != 0 for a in pixels.getchannel("A").tobytes()) != len(_placement(mask))):
        raise ValueError("Reviewed mask no longer matches the original pixels")
    return pixels


def _native_sizes(asset, mask, sheet):
    """Expose native pixels and a 2× downsample only if expanding is lossless."""
    pixels = _mask_pixels(sheet, mask)
    yield 1, pixels
    if asset["provenance"]["platform"] != "android" or pixels.width % 2 or pixels.height % 2:
        return
    reduced = pixels.resize((pixels.width//2, pixels.height//2), Image.Resampling.NEAREST)
    if reduced.resize(pixels.size, Image.Resampling.NEAREST).tobytes() == pixels.tobytes():
        yield 2, reduced


def _options(target, donor_index, reviews):
    fp = target["fingerprints"]
    shape = fp["shape"]
    for asset, mask, scale, donor_fp in donor_index.get(shape, ()):
        if donor_fp["exact"] == fp["exact"]:
            match = "exact_pixels"
        elif donor_fp["palette_partition"] == fp["palette_partition"]:
            match = "palette_partition"
        else:
            continue
        yield {"target_mask": target["id"], "target_reviews": reviews.get(target["id"], []),
               "donor_asset": asset["id"], "donor_mask": mask["id"], "donor_reviews": reviews.get(mask["id"], []),
               "donor_scale": scale, "target_position": [target["frame_rect"][i]+target["bounds"][i] for i in (0, 1)],
               "pixels": target["pixel_count"], "match": match,
               "palette_pairs_rgba": ([{"from": donor, "to": target}
                   for donor, target in zip(donor_fp["canonical_palette_rgba"], fp["canonical_palette_rgba"])
                   if donor != target] if match == "palette_partition" else [])}


def _rank(asset, masks, donor_index, reviews, limit=5, min_parts=2):
    # Each placement is in sheet coordinates. Duplicate or overlapping native
    # rectangles cannot double count coverage or prescribe conflicting writes.
    beam = [([], frozenset(), 0)]
    seen = set()
    eligible = 0
    for mask in sorted(masks, key=lambda m: (-m["pixel_count"], m["id"])):
        placement = _placement(mask)
        if placement in seen:
            continue
        seen.add(placement)
        options = sorted(_options(mask, donor_index, reviews),
                         key=lambda row: (row["match"] != "exact_pixels", row["donor_scale"],
                                          row["donor_asset"], row["donor_mask"]))
        if not options:
            continue
        eligible += 1
        extended = [(parts + [option], used | placement,
                     exact + (len(placement) if option["match"] == "exact_pixels" else 0))
                    for parts, used, exact in beam if not used & placement for option in options[:limit]]
        # Keep starters and multi-part proposals separately so one large
        # single region cannot crowd out every smaller composite.
        buckets = defaultdict(list)
        for state in sorted(beam + extended, key=lambda row: (-len(row[1]), -row[2], -len(row[0]))):
            bucket = buckets[min(2, len(state[0]))]
            if len(bucket) < limit:
                bucket.append(state)
        beam = [state for bucket in buckets.values() for state in bucket]
    solutions = sorted((state for state in beam if len(state[0]) >= min_parts),
                       key=lambda row: (-len(row[1]), -row[2], -len(row[0])))[:limit]
    return ([{"target_asset": asset["id"], "parts": parts, "covered_pixels": len(used),
              "exact_pixels": exact, "decision": "pending", "promotes_recipe": False}
             for parts, used, exact in solutions], eligible)


def _explore_masks(mobile, android):
    targets, donors = defaultdict(set), defaultdict(set)
    for asset in mobile:
        for mask in asset["candidates"]:
            for scale in (1, 2):
                targets[footprint(mask, scale)].add(mask["id"])
    for asset in android:
        for mask in asset["candidates"]:
            key = footprint(mask)
            if key in targets:
                donors[key].add(mask["id"])
    return ({mask for key in donors for mask in targets[key]},
            {mask for ids in donors.values() for mask in ids})


def rank_composites(report, reviews=(), *, catalog=None, read_source=load_source,
                    explore=False, reassess=False, limit=5):
    if report.get("schema") != SCHEMA:
        raise ValueError("Choose a Character Workshop census")
    report_hash = identity(report)
    states, accepted, review_gaps = mask_review_index(report, report_hash, reviews)
    if not 1 <= limit <= 25:
        raise ValueError("Search limit must be between 1 and 25")
    source = lru_cache(maxsize=1)(read_source)
    coverage, catalog_hash = catalog_coverage(report, catalog)
    android = original_sheets(report, "android")
    mobile = sorted(original_sheets(report, "mobile"), key=lambda asset: asset["provenance"]["source"])
    exact_sheets, donors = exact_sheet_index(android), defaultdict(list)
    android_by_id = {asset["id"]: asset for asset in android}
    targets_allowed = donor_masks = accepted
    if explore:
        shortlist = [asset for asset in mobile if reassess or asset["id"] not in coverage]
        targets_allowed, donor_masks = _explore_masks(shortlist, android)
        excluded = {key for key, state in states.items() if state != "accept"}
        targets_allowed -= excluded
        donor_masks -= excluded
    warnings = []
    usable_donors = 0
    for asset in android:
        masks = [c for c in asset["candidates"] if c["id"] in donor_masks]
        if not masks:
            continue
        try:
            sheet = load_sheet(asset, source)
            for mask in masks:
                for scale, image in _native_sizes(asset, mask, sheet):
                    fp = fingerprints(image)
                    donors[fp["shape"]].append((asset, mask, scale, fp))
                usable_donors += 1
        except (ValueError, KeyError, OSError, IndexError, TypeError) as exc:
            warnings.append({"asset_id": asset["id"], "message": str(exc)})

    rows = []
    for asset in mobile:
        prov = asset["provenance"]
        row = {"asset_id": asset["id"], "source": prov["source"], "entry": prov["entry"],
               "palette": prov["palette"], "layout": asset["layout"]["status"], "candidates": []}
        masks = [c for c in asset["candidates"] if c["id"] in targets_allowed]
        exact = []
        key = asset["fingerprints"]["exact"]
        if key in exact_sheets:
            try:
                if fingerprints(load_sheet(asset, source))["exact"] == key:
                    for target_id in exact_sheets[key]:
                        donor = android_by_id[target_id]
                        if fingerprints(load_sheet(donor, source))["exact"] == key:
                            exact.append(target_id)
            except (ValueError, KeyError, OSError, IndexError, TypeError) as exc:
                warnings.append({"asset_id": asset["id"], "message": f"Whole-sheet verification: {exc}"})
        row["catalog_recipes"] = coverage.get(asset["id"], [])
        row["exact_android_sheets"] = exact
        row["accepted_masks"] = sum(c["id"] in accepted for c in asset["candidates"])
        if exact and not reassess:
            row["status"] = "exact_android_sheet"
        elif row["catalog_recipes"] and not reassess:
            row["status"] = "catalog_reference"
        elif not asset["candidates"]:
            row["status"] = "no_extracted_masks"
        elif not masks:
            row["status"] = "no_outline_shortlist" if explore else "no_accepted_target_masks"
        elif not donors:
            row["status"] = "no_usable_android_donors"
        else:
            try:
                sheet = load_sheet(asset, source)
                for mask in masks:
                    _mask_pixels(sheet, mask)
                total = sum(value != 0 for value in sheet.convert("RGBA").getchannel("A").tobytes())
                proposals, row["matchable_masks"] = _rank(asset, masks, donors, accepted, limit=limit,
                                                         min_parts=1 if explore else 2)
                for proposal in proposals:
                    proposal["visible_target_pixels"] = total
                    proposal["uncovered_pixels"] = total - proposal["covered_pixels"]
                    proposal["exact_visible_sheet"] = (total > 0 and proposal["exact_pixels"] == total
                                                       and proposal["uncovered_pixels"] == 0)
                    proposal["exploratory"] = explore
                    proposal["id"] = identity(proposal)
                row["candidates"] = proposals
                row["status"] = "pending_candidate_review" if proposals else "insufficient_nonoverlapping_matches"
            except (ValueError, KeyError, OSError, IndexError, TypeError) as exc:
                row["status"] = "source_unavailable"
                warnings.append({"asset_id": asset["id"], "message": str(exc)})
        rows.append(row)
    rows.sort(key=lambda row: row["asset_id"])
    return {"schema": RANKING_SCHEMA, "census_sha256": report_hash, "catalog_sha256": catalog_hash,
            "mode": "exploratory_original_pixels" if explore else "reviewed_original_pixels",
            "reassess_existing": reassess, "search_limit": limit,
            "accepted_masks": len(accepted), "usable_android_donors": usable_donors,
            "review_gaps": review_gaps, "warnings": warnings, "targets": rows,
            "sources": report["sources"], "counts": dict(Counter(row["status"] for row in rows))}


def review_composite(ranking, candidate_id, decision, reviewer, note):
    if ranking.get("schema") != RANKING_SCHEMA:
        raise ValueError("Choose a Character Workshop reconstruction ranking")
    if decision not in ("accept", "reject", "needs_changes") or not reviewer.strip() or not note.strip():
        raise ValueError("Explicit decision, reviewer and rationale required")
    matches = [p for row in ranking["targets"] for p in row["candidates"] if p["id"] == candidate_id]
    if len(matches) != 1:
        raise ValueError("Composite candidate absent or ambiguous")
    return {"schema": "fforacle.character_workshop.reconstruction_review/1",
            "ranking_sha256": identity(ranking), "candidate_sha256": identity(matches[0]),
            "candidate_id": candidate_id, "decision": decision, "reviewer": reviewer.strip(),
            "note": note.strip(), "promotes_recipe": False}
