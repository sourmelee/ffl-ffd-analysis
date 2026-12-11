"""Pair and measure unresolved party animation keys without writing recipes."""
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
import re
import struct

from ..characters.parser import parse_chara_set_android, parse_chara_set_mobile
from ..effects.archive import AnmRecord
from ..jobs.parser import parse_jobs_android, parse_jobs_mobile
from ..mobile import field_chara
from ..sprites.battle_spec import android_record, mobile_record
from .core import SCHEMA, digest, fingerprints, identity
from .inventory import decode_member, load_source
from .pose_alignment import Comparison, PoseGap, android_pose, check_offset, mobile_pose
from .reconstruction import catalog_coverage, exact_sheet_index, original_sheets
from .review_queue import read_decisions

POSE_SCHEMA = "fforacle.character_workshop.party_poses/1"
POSE_REVIEW = "fforacle.character_workshop.party_pose_review/1"
MODEL = "native-party-key-alignment/1"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STUDY = ROOT / "local" / "character_party_pose_coverage.json"
DEFAULT_REVIEWS = ROOT / "local" / "party_pose_reviews"


def _looks(files, platform):
    mobile = platform == "mobile"
    members = (parse_chara_set_mobile if mobile else parse_chara_set_android)(files["chara_set.dat"])
    jobs = (parse_jobs_mobile if mobile else parse_jobs_android)(files["boot_data.dat"])
    for member in members:
        if not member["name"] or member["level"] <= 0 or member["f186"] == 0:
            continue
        own = member["f186"], member["f187"]
        common = member["id"], member["name"]
        for context, record in (("field", member["f188"]), ("battle", member["f189"])):
            yield (*common, context, None, ""), (own, record)
        cut = member["f173"]
        if member["job"] == 1 and cut in (0, 1):
            slot = 1+2*cut
            for job in jobs:
                body = job["body"]
                if len(body) > slot+1 and body[slot] and job["name"]:
                    yield (*common, "job", job["id"], job["name"]), ((body[slot], member["f190"]), body[slot+1])


def _fields(files, platform, record):
    if record != 1:
        raise PoseGap("field_template_unverified")
    if platform == "mobile":
        section = field_chara.anim_section(files["boot_data.dat"])
        if record >= field_chara.record_count(section):
            raise PoseGap("missing_record")
        return field_chara.parse_record(section, record), "boot_data.dat"
    field = files["field_anm.dat"]
    if record >= struct.unpack_from("<I", field)[0]:
        raise PoseGap("missing_record")
    offset = struct.unpack_from("<I", field, (record+1)*4)[0]
    return AnmRecord.parse(field, offset), "field_anm.dat"


def _record(files, platform, context, number):
    if context == "field":
        return _fields(files, platform, number)
    if platform == "mobile":
        return mobile_record(files["btlanm.dat"], number), "btlanm.dat"
    return android_record(files["btlanm_sp.dat"], number), "btlanm_sp.dat"


def _android_stem(asset):
    match = re.fullmatch(r"fldchr(\d+)_(\d+)\.(?:png|dat)", asset["provenance"]["member"])
    return tuple(map(int, match.groups())) if match else None


def _side(asset, files, record, record_member):
    provenance = asset["provenance"]
    return {"asset_id": asset["id"], "provenance": provenance, "size": asset["size"],
            "record": record, "record_member": record_member, "record_sha256": digest(files[record_member]),
            "member_table_sha256": digest(files["chara_set.dat"]),
            "job_table_sha256": digest(files["boot_data.dat"])}


def _image(asset, files):
    provenance = asset["provenance"]
    blob = files[provenance["member"]]
    if digest(blob) != provenance["member_sha256"]:
        raise ValueError(f"{provenance['member']}: member changed since the census")
    image = decode_member(blob, provenance)
    if list(image.size) != asset["size"]:
        raise ValueError("Source dimensions changed since the census")
    return image.convert("RGBA")


def _sha(comparison, pose_id):
    return identity([MODEL, pose_id, comparison.mobile.fingerprint(), comparison.android.fingerprint()])


def _keys(mobile, android):
    for animation in range(max(len(mobile.anims), len(android.anims))):
        mc = len(mobile.anims[animation].frames) if animation < len(mobile.anims) else 0
        ac = android.anims[animation][0] if animation < len(android.anims) else 0
        for key in range(max(mc, ac)):
            if mc == 0 or ac == 0:
                gap = "mobile_only_animation" if mc else "android_only_animation"
            elif mc != ac:
                gap = "key_count_mismatch"
            else:
                gap = None
            yield animation, key, gap, mc, ac


def review_index(events):
    groups = defaultdict(list)
    for event in events:
        if isinstance(event, dict) and event.get("schema") == POSE_REVIEW and isinstance(event.get("pose"), str):
            groups[event["pose"]].append(event)
    return groups


def apply_reviews(row, comparison, events):
    row.pop("reviewed_score", None)
    row.pop("reviewed_offset", None)
    row["review"] = "pending"
    current = set()
    skipped = 0
    for event in events:
        offset = event.get("offset")
        verdict = event.get("decision")
        try:
            if (event.get("binding") != row["binding"] or verdict not in ("accept", "reject", "needs_changes")
                    or event.get("promotes_recipe") is not False or len(offset) != 2
                    or any(not isinstance(event.get(k), str) or not event[k].strip() for k in ("reviewer", "note"))):
                raise ValueError("Invalid pose decision")
            check_offset(*offset)
            current.add((verdict, *offset))
        except (ValueError, TypeError):
            skipped += 1
    row["ignored_reviews"] = skipped
    if len(current) > 1:
        row["review"] = "conflict"
    elif current:
        verdict, dx, dy = next(iter(current))
        row["review"] = verdict
        if verdict == "accept":
            row["reviewed_offset"] = [dx, dy]
            if comparison is not None:
                row["reviewed_score"] = comparison.score(dx, dy)


def make_review(row, comparison, dx, dy, decision, reviewer, note):
    if (row.get("status") != "comparable" or _sha(comparison, row["id"]) != row.get("binding")
            or decision not in ("accept", "reject", "needs_changes") or not reviewer.strip() or not note.strip()):
        raise ValueError("Choose a current comparable pose, decision, reviewer and rationale")
    check_offset(dx, dy)
    return {"schema": POSE_REVIEW, "pose": row["id"], "binding": row["binding"], "offset": [dx, dy],
            "decision": decision, "reviewer": reviewer.strip(), "note": note.strip(), "promotes_recipe": False}


def load_comparison(pair, row, read_source=load_source):
    sides = []
    for platform, draw in (("mobile", mobile_pose), ("android", android_pose)):
        side = pair[platform]
        proven = side["provenance"]
        files, source_hash, _ = read_source(Path(proven["source"]), platform)
        if (source_hash != proven["source_sha256"]
                or digest(files[side["record_member"]]) != side["record_sha256"]
                or digest(files["chara_set.dat"]) != side["member_table_sha256"]
                or digest(files["boot_data.dat"]) != side["job_table_sha256"]):
            raise ValueError("Pose source or native record changed")
        record, member = _record(files, platform, pair["context"], side["record"])
        if member != side["record_member"] or record is None:
            raise ValueError("Pose native record is unavailable")
        sides.append(draw(record, _image(side, files), row["animation"], row["key"]))
    result = Comparison(*sides)
    if _sha(result, row["id"]) != row.get("binding"):
        raise ValueError("Pose evidence changed")
    return result


def _rank_pair(pair, mrec, arec, ms, ans, reviews, radius, limit):
    cache = {}
    for animation, key, gap, mc, ac in _keys(mrec, arec):
        pose_id = identity([pair["id"], animation, key])
        row = {"id": pose_id, "animation": animation, "key": key, "mobile_keys": mc, "android_keys": ac}
        if gap:
            row["status"] = gap
        else:
            try:
                comparison = Comparison(mobile_pose(mrec, ms, animation, key), android_pose(arec, ans, animation, key))
                if not comparison.mobile_count or not comparison.android_count:
                    row.update(status="blank_platform_pose", baseline=comparison.score(0, 0))
                else:
                    hashes = comparison.mobile.fingerprint(), comparison.android.fingerprint()
                    if hashes not in cache:
                        cache[hashes] = comparison.score(0, 0), comparison.rank(radius, limit)
                    baseline, ranked = cache[hashes]
                    row.update(status="comparable", binding=identity([MODEL, pose_id, *hashes]),
                               baseline=baseline, ranked=ranked, review="pending")
                    apply_reviews(row, comparison, reviews.get(pose_id, ()))
            except PoseGap as exc:
                row["status"] = str(exc)
        yield row


def analyze(census, *, catalog, android_path=None, source_names=(), reviews=(), radius=4, limit=3,
            read_source=load_source):
    if census.get("schema") != SCHEMA:
        raise ValueError("Choose a Character Workshop census")
    check_offset(radius, 0)
    if radius < 0 or not 1 <= limit <= 10:
        raise ValueError("Choose radius 0–24 and a result limit of 1–10")
    android = original_sheets(census, "android")
    paths = {Path(a["provenance"]["source"]) for a in android}
    if android_path:
        chosen = Path(android_path).resolve()
    elif len(paths) == 1:
        chosen = next(iter(paths))
    else:
        raise ValueError("Choose one Android census source with --android")
    if chosen not in paths:
        raise ValueError("Android source is not present in the census")
    android = [a for a in android if Path(a["provenance"]["source"]) == chosen]
    mobile = original_sheets(census, "mobile")
    coverage, catalog_hash = catalog_coverage({"assets": [*mobile, *android]}, catalog)
    exact = exact_sheet_index(android)
    android_by_id = {a["id"]: a for a in android}
    af, ah, _ = read_source(chosen, "android")
    if any(a["provenance"]["source_sha256"] != ah for a in android):
        raise ValueError("Android source changed since the census")
    android_assets = {}
    for asset in sorted(android, key=lambda a: a["provenance"]["member"]):
        if (key := _android_stem(asset)) is not None:
            android_assets.setdefault(key, asset)
    android_looks = dict(_looks(af, "android"))
    groups = defaultdict(dict)
    for asset in mobile:
        p = asset["provenance"]
        if not source_names or Path(p["source"]).name in source_names:
            groups[Path(p["source"])][p["entry"], p["palette"]] = asset
    pairs, gaps, skip_counts, scoped = [], [], Counter(), set()
    android_record_for = lru_cache(maxsize=None)(lambda context, index: _record(af, "android", context, index))
    android_image_for = lru_cache(maxsize=24)(lambda key: _image(android_assets[key], af))
    decision_index = review_index(reviews)
    for path, mobile_assets in sorted(groups.items()):
        mf, mh, _ = read_source(path, "mobile")
        if any(a["provenance"]["source_sha256"] != mh for a in mobile_assets.values()):
            raise ValueError(f"{path.name}: source changed since the census")
        mobile_record_for = lru_cache(maxsize=None)(lambda context, index: _record(mf, "mobile", context, index))
        mobile_image_for = lru_cache(maxsize=24)(lambda key: _image(mobile_assets[key], mf))
        for look, (mobile_key, mi) in _looks(mf, "mobile"):
            member_id, name, context, job, job_name = look
            asset = mobile_assets.get(mobile_key)
            if asset is None:
                skip_counts["mobile_sheet_not_in_census"] += 1
                continue
            if asset["id"] in coverage:
                skip_counts["existing_recipe_reference"] += 1
                continue
            if any(fingerprints(_image(android_by_id[i], af))["exact"] == asset["fingerprints"]["exact"]
                   for i in exact.get(asset["fingerprints"]["exact"], ())):
                if fingerprints(mobile_image_for(mobile_key))["exact"] == asset["fingerprints"]["exact"]:
                    skip_counts["exact_native_sheet"] += 1
                    continue
            scoped.add(asset["id"])
            entry = {"mobile_asset": asset["id"], "source": str(path), "entry": mobile_key[0],
                     "palette": mobile_key[1], "member_id": member_id, "name": name, "context": context,
                     "job": job, "job_name": job_name}
            android_look = android_looks.get(look)
            if android_look is None:
                gaps.append({**entry, "status": "unmatched_member_or_job_identity"})
                continue
            android_key, ai = android_look
            if android_key not in android_assets:
                gaps.append({**entry, "status": "android_palette_sheet_missing"})
                continue
            if mi != ai:
                gaps.append({**entry, "status": "different_native_record", "records": [mi, ai]})
                continue
            donor = android_assets[android_key]
            if context == "field" and (asset["size"] != [80, 144] or donor["size"] != [256, 512]):
                gaps.append({**entry, "status": "field_template_size_mismatch"})
                continue
            try:
                mrec, mm = mobile_record_for(context, mi)
                arec, am = android_record_for(context, ai)
                if mrec is None or arec is None:
                    raise PoseGap("missing_record")
                pair = {**entry, "mobile": _side(asset, mf, mi, mm), "android": _side(donor, af, ai, am)}
                pair["id"] = identity([MODEL, pair])
                pair["poses"] = list(_rank_pair(pair, mrec, arec, mobile_image_for(mobile_key),
                                                android_image_for(android_key), decision_index, radius, limit))
                pairs.append(pair)
            except (ValueError, IndexError, KeyError, struct.error) as exc:
                gaps.append({**entry, "status": str(exc) if isinstance(exc, PoseGap) else "source_or_record_unavailable",
                             **({} if isinstance(exc, PoseGap) else {"detail": str(exc)})})
    result = {"schema": POSE_SCHEMA, "model": MODEL, "catalog_sha256": catalog_hash,
              "radius": radius, "limit": limit, "sources": census["sources"], "pairs": pairs, "gaps": gaps,
              "excluded_looks": dict(skip_counts), "scoped_mobile_occurrences": len(scoped)}
    result["summary"] = summarize(result)
    if decision_index:
        comparable_ids = {row["id"] for pair in pairs for row in pair["poses"] if row["status"] == "comparable"}
        result["unbound_reviews"] = sum(len(events) for key, events in decision_index.items() if key not in comparable_ids)
    return result


def summarize(report):
    out = {}
    pair_gaps = Counter(g["status"] for g in report["gaps"])
    for pair in report["pairs"]:
        group = out.setdefault(pair["context"], Counter())
        group["pairs"] += 1
        for row in pair["poses"]:
            group[f"status_{row['status']}"] += 1
            if row["status"] != "comparable":
                continue
            group[f"review_{row['review']}"] += 1
            group["ignored_reviews"] += row.get("ignored_reviews", 0)
            top = row["ranked"][0]
            group["visible_mobile"] += top["mobile_visible"]
            group["baseline_overlap"] += row["baseline"]["overlap"]
            group["ranked_overlap"] += top["overlap"]
            group["ranked_exact_rgba"] += top["exact_rgba"]
            group["ranked_exact_poses"] += int(top["exact_pose"])
            group["ranked_no_overlap"] += int(top["overlap"] == 0)
            group["ranked_shifted"] += int(bool(top["dx"] or top["dy"]))
            if selected := row.get("reviewed_score"):
                group["accepted_overlap"] += selected["overlap"]
                group["accepted_visible_mobile"] += selected["mobile_visible"]
                group["accepted_exact_poses"] += int(selected["exact_pose"])
    return {"by_context": {k: dict(v) for k, v in sorted(out.items())}, "pair_gaps": dict(pair_gaps)}


def read_pose_reviews(directory=DEFAULT_REVIEWS):
    return read_decisions(directory)
