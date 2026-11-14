"""Read-only map-cell inspection over captured renderer state and tile traces."""
from __future__ import annotations

from ..sprites.mobile_tile_to_android import load_android_mc_png, make_source_provider
from ..mobile.maps import parse_map


MATCH_REASONS = {
    "approved_conversion": "Approved Mobile-to-Android conversion",
    "override_palette": "Manual palette-specific match",
    "override_chapter": "Manual tileset match",
    "palette": "Stored statistical palette match (not confirmed identity)",
    "chapter": "Stored statistical sheet match (not confirmed identity)",
    "aggregate": "Borrowed cross-chapter statistical relation (unverified)",
    "numeric_fallback": "Numeric-ID fallback (unverified)",
}


def crop_tile(image, tile, size):
    if image is None or image.width < size:
        return None
    columns = image.width // size
    x, y = (tile % columns) * size, (tile // columns) * size
    return image.crop((x, y, x+size, y+size)) if y+size <= image.height else None


def android_cell(record, context, col, row, layer, provider, obb):
    if context.get("map_key") != record.key:
        raise ValueError("Displayed map changed; click a cell again.")
    parsed = context["parsed"]
    if not (0 <= col < parsed["w"] and 0 <= row < parsed["h"]):
        raise ValueError("Cell is outside the map")
    rows = context.get("raw_parsed", parsed)["layers"]
    result = {"key": record.key, "col": col, "row": row, "layer": layer,
              "layers": list(range(len(rows))), "platform": "android", "images": {}, "sources": [], "lines": []}
    index = row * parsed["w"] + col
    if not (0 <= layer < len(rows)) or index >= len(rows[layer]):
        result["lines"].append("This layer has no tile plane at this cell.")
        return result
    visible = layer < len(parsed["layers"]) and index < len(parsed["layers"][layer])
    mc_type, hb, tile = parsed["layers"][layer][index] if visible else rows[layer][index]
    result.update(tile=tile, slot=hb, word=(hb << 8) | tile, visible=visible)
    result["lines"].append(f"Layer {layer} · map cell ({col}, {row}) · tile {tile} · sheet slot {hb}")
    if not visible:
        result["lines"].append("Layer is hidden; previews describe its tile, not the displayed composite.")
    if tile == 0 and hb == 0:
        result["lines"].append("Clear tile word: the Android map renderer draws no tile here.")
        return result
    requested = context["resolve_cell"](mc_type, hb)
    target = context.get("overrides", {}).get(requested, requested)
    mc, variant = target
    result["target"] = target
    result["lines"].append(f"Android destination: mc{mc}_{variant}.png")
    if requested != target:
        result["lines"].append(f"View override replaces mc{requested[0]}_{requested[1]} with this destination.")
    original = load_android_mc_png(obb, mc, variant)
    if original is None and variant != 0:
        original = load_android_mc_png(obb, mc, 0)
        if original is not None:
            result["lines"].append(f"Android original preview falls back from unavailable variant {variant} to variant 0.")
    result["images"]["android"] = crop_tile(original, tile, context.get("tile_size", 32))
    sheet = provider(mc, variant)
    trace = getattr(provider, "provenance", {}).get(target)
    if sheet is None:
        result["lines"].append("No Mobile sheet could be produced. The mixed map uses its missing-sheet placeholder.")
        return result
    if trace is None:
        result["images"]["replacement"] = crop_tile(sheet, tile, 32)
        result["lines"].append("Replacement is available, but provenance was not captured. Refresh Maps and inspect again.")
        return result
    columns = sheet.width // trace.target_size[0]
    details = trace.describe(tile % columns, tile // columns) if columns else None
    if details is None:
        result["lines"].append("Tile is outside the replacement sheet.")
        return result
    result["images"]["replacement"] = details["image"]
    result["trace"] = details
    binding = provider.resolutions.get(target)
    if binding:
        result["lines"].append("Why: " + MATCH_REASONS.get(binding.method, binding.method))
        if binding.variant != variant:
            result["lines"].append(f"Variant fallback: binding targets mc{mc}_{binding.variant}; requested variant is {variant}.")
        if binding.evidence_chapter:
            result["lines"].append(f"Statistical relation borrowed from {binding.evidence_chapter}.")
    result["lines"].append("Rendered action: " + details["action"])
    context_info = details["context"]
    if context_info.get("binding_method") == "pending_review":
        result["lines"].append("This older conversion is pending review. The view uses Android artwork.")
    elif context_info.get("binding_method") == "approved_unavailable":
        reason = provider.approved_unavailable.get(target, "")
        result["lines"].append(f"The approved conversion is unavailable. The view uses Android artwork. {reason}")
    elif context_info.get("binding_method") == "approved_conversion" and context_info.get("build_note"):
        result["lines"].append(context_info["build_note"])
    elif context_info.get("build_chapter"):
        result["lines"].append(f"Saved recipe: {context_info['build_chapter']} · {context_info.get('build_note') or 'unnamed build'}")
        sharing = context_info.get("build_sharing") or {"mode": "legacy"}
        result["lines"].append("Recipe sharing: " + sharing.get("mode", "legacy") +
            (" · " + ", ".join(sharing.get("chapters", [])) if sharing.get("mode") == "selected" else ""))
    if context_info.get("adaptation_warning"):
        result["lines"].append(context_info["adaptation_warning"])
    for step in details["contributors"]:
        if step["source"].get("platform") == "mobile":
            crop = trace.crop(step)
            result["sources"].append({"step": step, "image": crop})
    if not result["sources"]:
        result["lines"].append("No visible Mobile pixels contribute to this replacement cell.")
    elif len(result["sources"]) > 1:
        result["lines"].append("Multiple Mobile cells contribute to this tile.")
    result["lines"].append("Operation history (earlier steps may be superseded):")
    for step in details["history"]:
        source = step["source"]
        if source.get("platform") == "android":
            result["lines"].append(f"{step['action']}: mc{source.get('mc_id')}_{source.get('variant')} · cell {step['cell']}")
        else:
            result["lines"].append(source_label(step))
    result["lines"].extend(details["warnings"])
    if details["transparent"]:
        result["lines"].append("Replacement is transparent. Transparency alone does not prove a missing asset.")
    if details["adaptation"] not in ("native", "verbatim"):
        result["lines"].append("Color adaptation: " + details["adaptation"])
    from .gap_review import classify_tile, animated_tiles
    issue = classify_tile(result["images"].get("android"), details["image"], details,
                          animated=tile in (animated_tiles(obb, mc) or set()),
                          method=binding.method if binding else None)
    if issue:
        result["coverage"] = issue
        result["lines"].append("Coverage review: " + issue["category"] + " · " + issue["reason"])
    return result


def source_label(step):
    source = step["source"]
    palette = source.get("palette_kind", "native")
    colors = (f"native palette {source.get('palette', 0)}" if palette == "native"
              else f"{palette} palette (selection {source.get('palette', 0)})")
    text = (f"{step['action']}: {source.get('chapter') or 'unknown chapter'} · "
            f"cpk{source.get('cpk_entry')} · {colors} · cell {step['cell']}")
    if step.get("flip_h"):
        text += " · flipped horizontally"
    if source.get("palette_fallback"):
        text += f" · requested palette {source.get('requested_palette')} unavailable; palette 0 used"
    return text


def mobile_cell(record, col, row, layer, data, visible=True):
    native = parse_map(record.parsed["_raw_chunk"])
    if not (0 <= col < native["w"] and 0 <= row < native["h"]):
        raise ValueError("Cell is outside the map")
    result = {"key": record.key, "col": col, "row": row, "layer": layer, "platform": "mobile",
              "layers": list(range(len(native["layers"]))), "images": {}, "sources": [], "lines": []}
    plane = native["layers"][layer] if 0 <= layer < len(native["layers"]) else None
    if plane is None:
        result["lines"].append("This native Mobile layer has no tile plane.")
        return result
    word = plane[row * native["w"] + col]
    slot, tile = word >> 8, word & 255
    result.update(word=word, tile=tile, slot=slot)
    if slot not in (0, 1) or native["tilesets"][slot] < 0:
        result["lines"].append("This Mobile tile references an unconfigured sheet slot.")
        return result
    cpk, palette = native["tilesets"][slot], native["palettes"][slot]
    provider = make_source_provider(data.sp_slots, getattr(data, "sp_paths", {}))
    image = provider(record.slot, cpk, palette)
    source = provider.describe_source(record.slot, cpk, palette)
    # The existing native map renderer addresses a fixed sixteen-column grid.
    x, y = tile % 16 * 16, tile // 16 * 16
    crop = image.crop((x, y, x+16, y+16)) if image and x+16 <= image.width and y+16 <= image.height else None
    step = {"source": source, "cell": (tile % 16, tile // 16), "action": "Native Mobile map cell", "flip_h": False}
    result["sources"] = [{"step": step, "image": crop}] if crop is not None else []
    result["lines"] = [f"Layer {layer} · map cell ({col}, {row}) · tile {tile} · sheet slot {slot}", source_label(step)]
    if not visible:
        result["lines"].append("Layer is hidden; this is its native source tile.")
    if crop is None:
        result["lines"].append("Native tile is unavailable or outside the source sheet.")
    return result
