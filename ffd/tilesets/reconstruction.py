"""Replay explicit Mobile tile donors against an Android destination layout."""

import hashlib
import json
from pathlib import Path

from PIL import Image

from ..images.palette import replace_rgb
from .geometry import RETAINED_ANDROID, shared_cells
from .recipe_materials import cell


def fingerprint(sheet):
    return hashlib.sha256(sheet.convert("RGBA").tobytes()).hexdigest()


def _fit_outline_rows(art, reference):
    """Fit the visible width of each Mobile row to the corresponding Android row."""
    fitted = Image.new("RGBA", art.size)
    source_alpha = art.getchannel("A")
    reference_alpha = reference.getchannel("A")
    for y in range(art.height):
        row = (0, y, art.width, y + 1)
        target = reference_alpha.crop(row).getbbox()
        if target is None:
            continue
        source = source_alpha.crop(row).getbbox()
        if source is None:
            raise ValueError("Mobile tile has no art on a row required by the Android outline")
        pixels = art.crop((source[0], y, source[2], y + 1))
        pixels = pixels.resize((target[2] - target[0], 1), Image.Resampling.NEAREST)
        fitted.paste(pixels, (target[0], y))
    fitted.putalpha(reference_alpha)
    return fitted


def _apply_overlay(art, source_art, rows):
    """Copy a material through a 16×16 mask at the native Mobile scale."""
    if len(rows) != 16:
        raise ValueError("Tile overlay needs 16 mask rows")
    bits = [int(row, 16) for row in rows]
    if any(not 0 <= row < 2**16 for row in bits):
        raise ValueError("Tile overlay rows must fit 16 bits")
    mask = Image.new("L", (16, 16))
    mask.putdata([255 if row & (1 << x) else 0 for row in bits for x in range(15, -1, -1)])
    mask = mask.resize(art.size, Image.Resampling.NEAREST)
    return Image.composite(source_art, art, mask)


def render_layout(path, sources, android, *, seed=None, fill=True, recipe_provider=None, native_provider=None,
                  layout_provider=None, trace=None):
    """Replay native atlases, bundled recipes, and relative donor layouts.

    Providers supply donor layouts without Android fallback. Only the current
    destination can fill its unmatched occupied cells from the Android sheet.
    """
    path = Path(path)
    spec = json.loads(path.read_text(encoding="utf-8"))
    if android is None or android.size != (512, 512) or fingerprint(android) != spec["android_sha256"]:
        raise ValueError(f"{spec['name']} requires its original Android tilesheet")
    donors = {}
    identities = {}
    if seed is not None:
        donors["recipe"] = seed
    for key, ref in spec.get("sources", {}).items():
        if recipe := ref.get("tileset_recipe"):
            sheet = recipe_provider(recipe) if recipe_provider else None
            size, label = (512, 512), recipe
            identity = {"chapter": recipe, "palette_kind": "recipe"}
        elif "tileset_layout" in ref:
            label = ref["tileset_layout"]
            sheet = None
            if layout_provider:
                seed_options = {"seed_recipe": ref["seed_recipe"]} if ref.get("seed_recipe") else {}
                sheet = layout_provider(path.parent / label, ref["target"], **seed_options)
            size = (512, 512)
            identity = {"chapter": ref["target"], "palette_kind": "recipe"}
        else:
            lookup = native_provider or sources.tileset
            sheet = lookup(ref["slot"], ref["entry"], ref["palette"])
            size = (256, 256)
            label = f"{ref['slot']} CPK {ref['entry']} palette {ref['palette']}"
            identity = {"chapter": ref["slot"], "cpk_entry": ref["entry"],
                        "palette": ref["palette"]}
        if sheet is None or sheet.size != size or fingerprint(sheet) != ref["sha256"]:
            raise ValueError(f"{spec['name']} requires {label}")
        recolored = replace_rgb(sheet, ref.get("palette_map"))
        donors[key] = recolored.resize((512, 512), Image.Resampling.NEAREST) if size == (256, 256) else recolored
        if trace is not None:
            if ref.get("palette_map"):
                identity["palette_kind"] = "reviewed recolor"
            identities[key] = identity

    out = Image.new("RGBA", (512, 512))
    cells, shared_actions = shared_cells(spec, donors)
    identity_source = spec.get("identity_source", "recipe" if seed is not None else None)
    if identity_source is not None and identity_source not in donors:
        raise ValueError(f"{spec['name']} requires its identity-layout donor")
    fit_outline = set(spec.get("fit_outline", ()))
    overlays = spec.get("overlays", {})
    copied = 0
    retained = []
    gaps = []
    if trace is not None:
        trace.context["build_note"] = spec["name"]
        trace.source_size = (32, 32)
        trace.target_size = (32, 32)
    for tile in range(256):
        reference = cell(android, tile, 32)
        destination = (tile % 16, tile // 16)
        if not reference.getchannel("A").getbbox():
            if trace is not None:
                trace.recipe_cell(destination, "Transparent Android layout cell", [])
            continue
        if shared_actions.get(tile) == RETAINED_ANDROID:
            out.paste(reference, (destination[0] * 32, destination[1] * 32))
            retained.append(tile)
            if trace is not None:
                trace.android(destination, android, RETAINED_ANDROID)
            continue
        source, source_tile = cells.get(str(tile), (identity_source, tile))
        art = cell(donors[source], source_tile, 32) if source is not None else None
        if art is not None and art.getchannel("A").getbbox():
            if trace is not None:
                identity = identities.get(source, {"chapter": "Bundled tileset recipe", "palette_kind": "recipe"})
                contributors = [(donors[source], (source_tile % 16, source_tile // 16), identity)]
            layers = overlays.get(str(tile), ())
            if isinstance(layers, dict):
                layers = (layers,)
            for overlay in layers:
                overlay_source, index = overlay["source"]
                overlay_art = cell(donors[overlay_source], index, 32)
                art = (_apply_overlay(art, overlay_art, overlay["mask"]) if "mask" in overlay else
                       Image.alpha_composite(art, overlay_art))
                if trace is not None:
                    identity = identities.get(overlay_source, {"chapter": "Bundled tileset recipe",
                                                                "palette_kind": "recipe"})
                    contributor = (donors[overlay_source], (index % 16, index // 16), identity)
                    if not any(img is contributor[0] and pos == contributor[1] for img, pos, _ in contributors):
                        contributors.append(contributor)
            if tile in fit_outline:
                art = _fit_outline_rows(art, reference)
            copied += 1
            if trace is not None:
                action = ("Approved Mobile cell with material overlays" if layers else
                          shared_actions.get(tile, "Approved Mobile cell"))
                trace.recipe_cell(destination, action, contributors)
        else:
            gaps.append(tile)
            if fill:
                art = reference
                if trace is not None:
                    trace.android(destination, android, "Approved Android fallback cell")
            elif trace is not None:
                trace.recipe_cell(destination, "Missing Mobile donor for occupied Android cell", [])
        if art is not None:
            out.paste(art, (tile % 16 * 32, tile // 16 * 32))
    if trace is not None:
        trace.finish(out)
    notes = [spec["name"], f"{copied} Mobile cells, {len(gaps) if fill else 0} Android fallback cells"]
    if retained:
        notes.append("Retained Android cells: " + ", ".join(map(str, retained)))
    if gaps and not fill:
        notes.append("Missing Mobile cells: " + ", ".join(map(str, gaps)))
    return out, notes, next(iter(donors.values()), None)
