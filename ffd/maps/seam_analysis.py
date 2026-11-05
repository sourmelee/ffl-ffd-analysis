"""Read-only layout-conditioned tile correspondence and excess edge contrast.

Layout equality means equal tile repetition under consistent renumbering, not
historical identity. Reports propose donors; they never install recipes.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import struct

import numpy as np
from PIL import Image

from ..mobile.maps import parse_map, parse_capk
from ..sprites.mobile_tile_to_android import make_source_provider, load_android_mc_png
from .cell_inspection import crop_tile
from .gap_review import animated_tiles
from .tile_quality import tile_structure


def native_planes(record):
    if record.platform == "mobile":
        m = parse_map(record.parsed["_raw_chunk"])
        if (m["w"], m["h"]) != (record.parsed["w"], record.parsed["h"]):
            raise ValueError("Native Mobile dimensions disagree with the catalogue")
        return m, m["layers"]
    return record.parsed, [None if not plane else [(hb << 8) | tile for _, hb, tile in plane]
                          for plane in record.parsed["layers"]]


def repetition(planes):
    labels, digest = {}, hashlib.sha256()
    for plane in planes:
        if plane is None:
            digest.update(b"absent")
            continue
        digest.update(b"plane")
        for word in plane:
            # Keep clear-word positions distinct from renumberable artwork.
            if word not in labels:
                labels[word] = len(labels) + 1
            digest.update(struct.pack(">I", 0 if word == 0 else labels[word]))
    return digest.hexdigest()


def informative(plane):
    counts = Counter(word for word in plane if word != 0)
    return len(counts) >= 4 and sum(n > 1 for n in counts.values()) >= 2 and sum(n-1 for n in counts.values()) >= 4


def discover_alignments(catalogue, index=None):
    """Index native full maps and nontrivial planes without consulting tile art."""
    cached, full, layers = {}, defaultdict(list), defaultdict(list)
    warnings = []
    for record in catalogue.mobile + catalogue.android:
        try:
            m, planes = native_planes(record)
            w, h = m["w"], m["h"]
            if any(p is not None and len(p) != w*h for p in planes):
                raise ValueError("Incomplete native tile plane")
            cached[record.key] = (m, planes)
            active = tuple(i for i, p in enumerate(planes) if p is not None)
            full[w, h, active, repetition([p for p in planes if p is not None])].append(record)
            for layer, plane in enumerate(planes):
                if plane is not None and informative(plane):
                    layers[w, h, repetition([plane])].append((record, layer))
        except (KeyError, ValueError, IndexError, TypeError, struct.error) as exc:
            warnings.append(f"{record.key}: {exc}")
    pairs = {}
    full_pairs = set()
    for records in full.values():
        for m in (r for r in records if r.platform == "mobile"):
            for a in (r for r in records if r.platform == "android"):
                full_pairs.add((m.key, a.key))
    for records in layers.values():
        for m, ml in (r for r in records if r[0].platform == "mobile"):
            for a, al in (r for r in records if r[0].platform == "android"):
                pairs[m.key, a.key, ml, al] = {"mobile": m.key, "android": a.key,
                    "mobile_layer": ml, "android_layer": al,
                    "evidence": "exact full-map repetition" if (m.key, a.key) in full_pairs and ml == al
                                else "exact layer repetition", "reviewed": False}
    if index is not None:
        for row in index.reviewed:
            if not index._valid_pair(row):
                continue
            for ml, al in row.get("layers", []):
                if index.aligned_layer(row["mobile"], row["android"], ml) != al:
                    continue
                pairs[row["mobile"], row["android"], ml, al] = {
                    "mobile": row["mobile"], "android": row["android"], "mobile_layer": ml,
                    "android_layer": al, "evidence": "independently reviewed layer", "reviewed": True}
    for pair in pairs.values():
        left=index.events.get(pair["mobile"]) if index is not None else None
        right=index.events.get(pair["android"]) if index is not None else None
        pair["event_evidence"]="agree" if left and right and left==right else "differ" if left and right else "unavailable"
    return sorted(pairs.values(), key=lambda p: (not p["reviewed"], p["evidence"] != "exact full-map repetition",
                   p["android"], p["mobile"], p["mobile_layer"], p["android_layer"])), warnings


def edge_contrast(left, right, direction):
    """Mean premultiplied RGB + alpha jump, normalized to 0..1."""
    def pixels(image):
        if image is None:
            return None
        a = np.asarray(image.convert("RGBA").resize((32, 32), Image.Resampling.NEAREST), dtype=float) / 255
        a[:, :, :3] *= a[:, :, 3:4]
        return a
    a, b = pixels(left), pixels(right)
    if a is None or b is None:
        return None
    x, y = (a[:, -1], b[:, 0]) if direction == "right" else (a[-1], b[0])
    return float(np.abs(x-y).mean())


def _geometry(step):
    source = step["source"]
    return (str(source.get("chapter", "")).replace(" ", "").casefold(),
            source.get("cpk_entry"), tuple(step["cell"]))


def crop_fingerprint(image):
    if image is None:
        return None
    pixels = np.array(image.convert("RGBA"))
    pixels[pixels[:,:,3] == 0,:3] = 0
    return hashlib.sha256(pixels.tobytes()).hexdigest()


def analyze_pair(mobile, android, ml, al, context, provider, data, *, reviewed=False,
                 threshold=0.08, include_animated=False, event_evidence="unavailable"):
    if not 0 <= threshold <= 1:
        raise ValueError("Edge threshold must be between 0 and 1")
    if event_evidence not in ("agree","differ","unavailable"):
        raise ValueError("Unsupported event evidence label")
    m, mp = native_planes(mobile)
    a, ap = native_planes(android)
    w, h = m["w"], m["h"]
    if (w, h) != (a["w"], a["h"]):
        raise ValueError("Map dimensions differ; coordinates cannot be compared")
    if not (0 <= ml < len(mp) and 0 <= al < len(ap)) or mp[ml] is None or ap[al] is None:
        raise ValueError("Selected layer is absent")
    if len(mp[ml]) != w*h or len(ap[al]) != w*h:
        raise ValueError("Selected plane is incomplete")
    exact = repetition([mp[ml]]) == repetition([ap[al]]) and informative(mp[ml])
    if not exact and not reviewed:
        raise ValueError("Layers do not have an exact repetition layout or independent reviewed alignment")
    if context.get("map_key") != android.key or (context["parsed"]["w"], context["parsed"]["h"]) != (w, h):
        raise ValueError("Displayed Android context changed; analyze again")
    planes = context["parsed"]["layers"]
    if al >= len(planes) or len(planes[al]) != w*h:
        raise ValueError(f"Enable Android layer {al} in the mixed Maps view before analyzing")
    native = make_source_provider(data.sp_slots, getattr(data, "sp_paths", {}))
    groups, assets, cells = [], {}, []
    group_index, originals, animation, mobile_animation = {}, {}, {}, {}
    for i, word in enumerate(mp[ml]):
        mc_type, hb, tile = planes[al][i]
        if hb == 0 and tile == 0:
            cells.append(None)
            continue
        requested = context["resolve_cell"](mc_type, hb)
        target = context.get("overrides", {}).get(requested, requested)
        key = (word, target, tile, requested)
        if key not in group_index:
            slot, source_tile = word >> 8, word & 255
            entry = m["tilesets"][slot] if slot < len(m["tilesets"]) else -1
            palette = m["palettes"][slot] if slot < len(m["palettes"]) else 0
            source_image = native(mobile.slot, entry, palette) if entry >= 0 else None
            source = native.describe_source(mobile.slot, entry, palette)
            # Native Mobile map addressing is sixteen columns, independent of sheet width.
            col, row = source_tile % 16, source_tile // 16
            source_crop = (source_image.crop((col*16, row*16, col*16+16, row*16+16))
                           if source_image and col*16+16 <= source_image.width and row*16+16 <= source_image.height else None)
            mc, variant = target
            reference_mc, reference_variant = requested
            if requested not in originals:
                orig = load_android_mc_png(data.obb_files or {}, reference_mc, reference_variant)
                fallback = orig is None and reference_variant != 0
                if fallback:
                    orig = load_android_mc_png(data.obb_files or {}, reference_mc, 0)
                originals[requested] = orig, (0 if fallback else reference_variant)
            original, actual_variant = originals[requested]
            reference_size = 32 if original is None or original.width >= 512 else 16
            replacement = provider(mc, variant)
            trace = getattr(provider, "provenance", {}).get(target)
            cols = replacement.width // 32 if replacement else 0
            target_cols = cols or 16
            details = trace.describe(tile % cols, tile // cols) if trace and cols else None
            expected = {"source": {"platform": "mobile", **source}, "cell": [col, row], "flip_h": False}
            contributors = details["contributors"] if details else []
            geometry = (len(contributors) == 1 and _geometry(contributors[0]) == _geometry(expected)
                        and not contributors[0].get("flip_h"))
            port_crop = details["image"] if details else crop_tile(replacement, tile, 32)
            android_crop = crop_tile(original, tile, reference_size)
            status = ("native source unavailable" if source_crop is None else
                      "native source transparent" if source_crop.getchannel("A").getbbox() is None else
                      "port tile unavailable" if port_crop is None else
                      "transparent in Android and port" if (android_crop is not None and android_crop.getchannel("A").getbbox() is None
                                                           and port_crop.getchannel("A").getbbox() is None) else
                      "port gap" if port_crop.getchannel("A").getbbox() is None else
                      "Android-derived" if any(s["source"].get("platform") == "android" for s in contributors) else
                      "matching source geometry" if geometry else "different or untraced donor")
            if mc not in animation:
                animation[mc] = animated_tiles(data.obb_files or {}, mc)
            if reference_mc not in animation:
                animation[reference_mc] = animated_tiles(data.obb_files or {}, reference_mc)
            if entry not in mobile_animation:
                try:
                    records = parse_capk(data.sp_slots[mobile.slot]["capk.dat"], entry)["tiles"]
                    mobile_animation[entry] = {t for t, rec in enumerate(records) if rec[3] or rec[10]}
                except (IndexError, KeyError, ValueError, TypeError, struct.error):
                    mobile_animation[entry] = None
            animated = (tile in (animation[mc] or set()) or tile in (animation[reference_mc] or set())
                        or source_tile in (mobile_animation[entry] or set()))
            unknown_animation = animation[mc] is None or animation[reference_mc] is None or mobile_animation[entry] is None
            number = len(groups)
            group_index[key] = number
            provenance = {k: deepcopy(v) for k, v in details.items() if k != "image"} if details else None
            group = {"id": number, "mobile_word": word, "android_word": (hb << 8) | tile,
                     "source": source, "source_cell": [col, row], "source_tile": source_tile,
                     "target": list(target), "target_tile": tile, "target_cell": [tile % target_cols, tile // target_cols],
                     "android_reference_target": list(requested),
                     "android_reference_variant": actual_variant, "status": status, "animated": animated,
                     "animation_unknown": unknown_animation, "positions": [], "provenance": provenance}
            group["tile_structure"]=tile_structure(source_crop,port_crop)
            group["crop_sha256"] = {name: crop_fingerprint(im) for name, im in (("mobile",source_crop),("android",android_crop),("port",port_crop))}
            group["crop_visible"] = {name: im.getchannel("A").getbbox() is not None if im is not None else None
                                     for name, im in (("mobile",source_crop),("android",android_crop),("port",port_crop))}
            groups.append(group)
            assets[number] = {"mobile": source_crop, "android": android_crop, "port": port_crop}
        number = group_index[key]
        groups[number]["positions"].append([i % w, i // w])
        cells.append(number)
    # One destination can have several source witnesses; retain every conflict.
    targets = defaultdict(list)
    for group in groups:
        targets[tuple(group["target"]), group["target_tile"]].append(group)
    for rows in targets.values():
        origins = {(r["source"].get("chapter"), r["source"].get("cpk_entry"), r["source"].get("palette"), tuple(r["source_cell"])) for r in rows}
        for group in rows:
            group["conflict"] = len(origins) > 1
            source_crop = assets[group["id"]]["mobile"]
            group["suggested_remap"] = None if (group["conflict"] or group["animated"] or source_crop is None
                                                or source_crop.getchannel("A").getbbox() is None) else {
                "destination": f"{group['target_cell'][0]},{group['target_cell'][1]}",
                "record": {"mobile_col": group["source_cell"][0], "mobile_row": group["source_cell"][1],
                           "src_chapter": group["source"].get("chapter"), "src_cpk": group["source"].get("cpk_entry"),
                           "src_palette": group["source"].get("palette", 0)}, "reviewed": False}
    seams, seam_index, skipped = [], {}, Counter()
    for i, left in enumerate(cells):
        for direction, j in (("right", i+1), ("down", i+w)):
            if j >= len(cells) or (direction == "right" and i % w == w-1):
                continue
            right = cells[j]
            if left is None or right is None:
                skipped["clear words"] += 1
                continue
            if not include_animated and (groups[left]["animated"] or groups[right]["animated"]):
                skipped["animated"] += 1
                continue
            pair = (left, right, direction)
            if pair not in seam_index:
                scores = {name: edge_contrast(assets[left][name], assets[right][name], direction)
                          for name in ("mobile", "android", "port")}
                if any(value is None for value in scores.values()):
                    seam_index[pair] = None
                else:
                    excess = scores["port"] - max(scores["mobile"], scores["android"])
                    seam_index[pair] = None
                    if excess >= threshold and excess > 0:
                        seam_index[pair] = len(seams)
                        seams.append({"left": left, "right": right, "direction": direction,
                            "scores": scores, "excess": excess, "positions": [],
                            "reason": "Port edge contrast exceeds both native baselines",
                            "animation_unknown": groups[left]["animation_unknown"] or groups[right]["animation_unknown"]})
            number = seam_index[pair]
            if number is not None:
                seams[number]["positions"].append([i % w, i // w])
            elif any(assets[left][k] is None or assets[right][k] is None for k in ("mobile", "android", "port")):
                skipped["unavailable tile"] += 1
    report = {"schema": "fforacle-seam-review-v1", "mobile": mobile.key, "android": android.key,
              "mobile_sha256": mobile.raw_hash, "android_sha256": android.raw_hash,
              "mobile_layer": ml, "android_layer": al, "dimensions": [w, h],
              "alignment": "independently reviewed layer" if reviewed else "exact repetition candidate; identity unconfirmed",
              "event_evidence":event_evidence,
              "exact_layer_repetition": exact, "threshold": threshold, "include_animated": include_animated,
              "layout_signature": repetition([mp[ml]]), "crop_fingerprint": "rgba-transparent-rgb-zero-v1",
              "scope": "selected tile plane, captured Android routing and current port snapshot; no composite or animation simulation",
              "view_overrides": [{"from": list(key), "to": list(value)} for key, value in context.get("overrides",{}).items()],
              "skipped_boundaries": dict(skipped), "correspondences": groups,
              "seams": sorted(seams, key=lambda row: -row["excess"]),
              "policy": "All suggested remaps are unreviewed coordinate witnesses. No mappings or recipes are modified."}
    return report, assets
