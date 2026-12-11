"""Versioned evidence, palette partitions and deliberately nonsemantic segmentation."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
import struct

from PIL import Image

SCHEMA = "fforacle.character_workshop/1"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def identity(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def fingerprints(image):
    """Exact visible RGBA, alpha and bijective visible-color partition; no scaling."""
    pixels = [(0, 0, 0, 0) if p[3] == 0 else p
              for p in image.convert("RGBA").getdata()]
    header = struct.pack(">II", *image.size)
    labels, palette, sequence = {}, [], bytearray()
    for p in pixels:
        if p not in labels:
            labels[p] = len(labels)
            palette.append(list(p))
        sequence.extend(struct.pack(">I", labels[p]))
    alpha = bytes(p[3] for p in pixels)
    return {"exact": digest(header + bytes(v for p in pixels for v in p)),
            "shape": digest(header + alpha),
            "palette_partition": digest(header + alpha + sequence),
            "canonical_palette_rgba": palette}


def regions(image):
    """4-connected visible regions; runs are [y, x, length] in frame coordinates."""
    w, h = image.size
    alpha = image.convert("RGBA").getchannel("A").tobytes()
    unseen = {i for i, a in enumerate(alpha) if a}
    while unseen:
        seed = min(unseen)
        unseen.remove(seed)
        stack, found = [seed], []
        while stack:
            i = stack.pop()
            found.append(i)
            x, y = i % w, i // w
            for nx, ny in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                j = ny*w+nx
                if 0 <= nx < w and 0 <= ny < h and j in unseen:
                    unseen.remove(j)
                    stack.append(j)
        runs = []
        for i in sorted(found):
            y, x = divmod(i, w)
            if runs and runs[-1][0] == y and runs[-1][1]+runs[-1][2] == x:
                runs[-1][2] += 1
            else:
                runs.append([y, x, 1])
        xs, ys = [i % w for i in found], [i // w for i in found]
        yield {"bounds": [min(xs), min(ys), max(xs)+1, max(ys)+1],
               "pixel_count": len(found), "mask_runs": runs}


def analyze_sheet(image, provenance, *, frames=None, layout_evidence=None):
    """Index a source occurrence. Supplied frames are rectangles, never inferred poses.

    No frames means unknown layout and no component segmentation across a whole atlas.
    Original palette indices/palette bytes are fingerprinted separately from RGBA.
    """
    required = ("source", "source_sha256", "member", "member_sha256", "platform", "namespace")
    if any(not provenance.get(k) for k in required):
        raise ValueError("Incomplete provenance")
    for key in ("source_sha256", "member_sha256"):
        value = provenance[key]
        if (not isinstance(value, str) or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)):
            raise ValueError("Invalid provenance hash")
    if provenance["namespace"] not in ("original", "custom"):
        raise ValueError("Unknown namespace")
    if provenance["platform"] not in ("android", "mobile", "custom"):
        raise ValueError("Unknown platform")
    if provenance["platform"] == "custom" and provenance["namespace"] != "custom":
        raise ValueError("Custom sources require the custom namespace")
    if frames is not None and not layout_evidence:
        raise ValueError("Explicit frame layout requires evidence")
    row = {"id": identity(provenance), "provenance": deepcopy(provenance),
           "size": list(image.size), "fingerprints": fingerprints(image),
           "classification": "custom" if provenance["namespace"] == "custom" else "experimental",
           "layout": {"status": "unknown" if frames is None else "supplied_for_review",
                      "evidence": layout_evidence, "frames": []}, "candidates": []}
    if image.mode == "P":
        row["indexed"] = {"indices_sha256": digest(image.tobytes()),
                          "palette_rgb": image.getpalette(),
                          "transparency": list(image.info["transparency"]) if isinstance(
                              image.info.get("transparency"), bytes) else image.info.get("transparency")}
    for n, rect in enumerate(frames or []):
        if (len(rect) != 4 or any(type(v) is not int for v in rect)
                or not 0 <= rect[0] < rect[2] <= image.width
                or not 0 <= rect[1] < rect[3] <= image.height):
            raise ValueError("Frame rectangle outside sheet")
        frame = image.crop(tuple(rect))
        row["layout"]["frames"].append({"index": n, "rect": list(rect),
                                        "fingerprints": fingerprints(frame)})
        for region in regions(frame):
            isolated = Image.new("RGBA", frame.size)
            rgba = frame.convert("RGBA")
            for y, x, length in region["mask_runs"]:
                isolated.paste(rgba.crop((x, y, x+length, y+1)), (x, y))
            candidate = {"asset_id": row["id"], "frame": n, "frame_rect": list(rect),
                         "method": "visible-4-connected-v1", "semantic_role": "unknown",
                         "parent": "frame:"+str(n), "status": "pending",
                         "classification": row["classification"], **region,
                         "fingerprints": fingerprints(isolated.crop(tuple(region["bounds"])))}
            candidate["id"] = identity(candidate)
            row["candidates"].append(candidate)
    return row


def build_report(assets, sources=(), warnings=()):
    rows = sorted(assets, key=lambda a: a["id"])
    if len({a["id"] for a in rows}) != len(rows):
        raise ValueError("Duplicate source occurrences")
    groups = {}
    component_groups = {}
    for kind in ("exact", "shape", "palette_partition"):
        bank = defaultdict(list)
        for row in rows:
            bank[(row["provenance"]["namespace"], row["fingerprints"][kind])].append(row["id"])
        groups[kind] = [{"namespace": ns, "fingerprint": key, "assets": ids,
                         "status": "evidence_only"}
                        for (ns, key), ids in sorted(bank.items()) if len(ids) > 1]
        bank = defaultdict(list)
        for row in rows:
            for candidate in row["candidates"]:
                bank[(row["provenance"]["namespace"], candidate["fingerprints"][kind])].append(candidate["id"])
        component_groups[kind] = [{"namespace": ns, "fingerprint": key, "candidates": ids,
                                   "status": "evidence_only"}
                                  for (ns, key), ids in sorted(bank.items()) if len(ids) > 1]
    layouts = defaultdict(Counter)
    for row in rows:
        layouts[row["provenance"]["platform"]][row["layout"]["status"]] += 1
    return {"schema": SCHEMA, "sources": list(sources), "warnings": list(warnings),
            "assets": rows, "groups": groups, "component_groups": component_groups,
            "policy": {"automatic_promotion": False, "recipes_modified": False},
            "layout_coverage": {platform: dict(counts) for platform, counts in layouts.items()},
            "counts": {"assets": len(rows), "candidates": sum(len(a["candidates"]) for a in rows),
                       "unknown_layouts": sum(a["layout"]["status"] == "unknown" for a in rows)}}


def review_candidate(report, candidate_id, decision, reviewer, note):
    """Return a separate, report-bound human review event, never a recipe promotion."""
    if report.get("schema") != SCHEMA:
        raise ValueError("Unsupported report schema")
    candidates = [c for a in report["assets"] for c in a["candidates"] if c["id"] == candidate_id]
    if len(candidates) != 1:
        raise ValueError("Candidate absent or ambiguous")
    return mask_decision(identity(report), candidates[0], decision, reviewer, note)


def mask_decision(report_hash, candidate, decision, reviewer, note):
    if decision not in ("accept", "reject", "needs_changes") or not reviewer.strip() or not note.strip():
        raise ValueError("Explicit decision, reviewer and rationale required")
    return {"schema": "fforacle.character_workshop.review/1", "report_sha256": report_hash,
            "candidate_id": candidate["id"], "candidate_sha256": identity(candidate),
            "decision": decision, "reviewer": reviewer.strip(), "note": note.strip(),
            "promotes_recipe": False}


def validate_review(report, review):
    """Reject stale/edited review bindings before a future UI consumes a decision."""
    if review.get("schema") != "fforacle.character_workshop.review/1":
        raise ValueError("Unsupported review schema")
    expected = review_candidate(report, review["candidate_id"], review["decision"],
                                review["reviewer"], review["note"])
    if review != expected:
        raise ValueError("Review is stale or does not bind to this report/candidate")
    return True
