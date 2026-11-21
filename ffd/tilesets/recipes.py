"""Bundled, source-bound tileset reconstructions shared by previews and exports."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from PIL import Image


class RecipeUnavailable(ValueError):
    """The loaded assets do not match the sources the recipe was reviewed against."""


@lru_cache(maxsize=1)
def _bundle():
    path = Path(__file__).resolve().parents[2] / "data" / "tileset_recipes.json"
    return json.loads(path.read_text(encoding="utf-8"))


def recipes():
    return _bundle()["recipes"]


def approved_recipes():
    """Return the approved recipes eligible for automatic map and export selection."""
    return {tuple(recipe["target"]): key for key, recipe in recipes().items()
            if recipe["approved"] and recipe.get("automatic", True)}


def render_recipe(key, source_provider, android_provider, *, fill=False, trace=None, as_donor=False):
    """Replay verified material. Internal donors retain cells outside the final layout."""
    from ..maps.seam_analysis import crop_fingerprint
    from ..sprites.mobile_tile_to_android import _fill_missing_cells_from_android, preserve_android_empty_cells
    from .recipe_materials import Assembly, OPERATIONS
    from .geometry import copy_verified_mobile_cells, retain_verified_android_cells, verified_geometry

    registry = recipes()
    recipe = registry[key]
    label = recipe["label"]

    def checked_reference(rule):
        mc, variant = rule["target"]
        image = android_provider(mc, variant)
        if image is None or image.size != (512, 512) or crop_fingerprint(image) != rule["android_sha256"]:
            raise RecipeUnavailable(f"{label} requires the matching original Android mc{mc}_{variant} texture.")
        return image

    android = checked_reference(recipe)

    identities = recipe["sources"]
    sources = []
    for index, (chapter, entry, palette) in enumerate(identities):
        image = source_provider(chapter, entry, palette)
        expected = recipe.get("custom_source_sha256") if index == 0 else None
        if expected is None:
            expected = _bundle()["native_sources"][f"{chapter}/{entry}/{palette}"]
        if image is None or image.size != (256, 256) or crop_fingerprint(image) != expected:
            raise RecipeUnavailable(f"{label} requires {chapter} CPK{entry} palette {palette}.")
        sources.append(image)

    native = sources[0]
    if colors := recipe.get("source_palette"):
        recolor = getattr(source_provider, "with_palette", None)
        chapter, entry, _ = identities[0]
        recolored = recolor(chapter, entry, colors) if recolor else None
        if recolored is None or recolored.size != sources[0].size:
            raise RecipeUnavailable(f"{label} requires indexed access to {chapter} CPK{entry}.")
        sources[0] = recolored

    operation = recipe["operation"]
    assembly = Assembly(sources, clear=operation == "rift")
    if trace is not None:
        def source_info(identity):
            chapter, entry, palette = identity
            if hasattr(source_provider, "describe_source"):
                return source_provider.describe_source(chapter, entry, palette)
            return {"chapter": chapter, "cpk_entry": entry, "palette": palette, "palette_kind": "native"}

        identities = [source_info(identity) for identity in identities]
        if recipe.get("custom_source_sha256"):
            identities[0]["palette_kind"] = "custom"
        if colors:
            identities[0]["palette_kind"] = "bundled fitted"
        mc, variant = recipe["target"]
        primary = Image.new("RGBA", (256, 256)) if operation == "linked_ship" else assembly.image.copy()
        trace.begin(primary, {"mobile_source": identities[0],
                    "android_target": {"mc_id": mc, "variant": variant}})
        trace.context.update(recipe=key, build_note=label, binding_method="bundled_recipe", fill_variant=variant)

    def apply_rule(rule, reference, ancestors):
        if base_key := rule.get("base_recipe"):
            if base_key in ancestors:
                raise ValueError(f"{label} has a cycle in its base recipes.")
            base = registry[base_key]
            if base["sources"] != recipe["sources"]:
                raise ValueError(f"{label} must use the same sources as {base['label']}.")
            apply_rule(base, checked_reference(base), ancestors | {base_key})

        operation = rule["operation"]
        parameters = rule.get("parameters", {})
        if operation == "shoreline":
            from .shoreline import fill_shoreline
            geometry = checked_reference(registry[rule["geometry_reference"]])
            fill_shoreline(assembly, reference, geometry, **parameters)
        elif operation != "copy":
            if operation == "sepia":
                parameters = {"colors": _bundle()["sepia_palette"]}
            OPERATIONS[operation](assembly, reference, parameters)

    apply_rule(recipe, android, {key})
    output = assembly.image.resize((512, 512), Image.Resampling.NEAREST)
    if crop_fingerprint(output) != recipe["result_sha256"]:
        raise ValueError(f"{label} produced pixels that differ from its reviewed output.")
    if as_donor:
        return output

    if trace is not None:
        for tile, (action, donors) in assembly.changes.items():
            trace.recipe_cell((tile % 16, tile // 16), action,
                              [(sources[i], (t % 16, t // 16), identities[i]) for i, t in donors])
    geometry = verified_geometry(native, android, *recipe["target"])
    if geometry:
        copy_verified_mobile_cells(output, sources[0], geometry, trace=trace)
        retain_verified_android_cells(output, android, geometry, trace)
    if fill:
        output = _fill_missing_cells_from_android(output, android, trace=trace)
    preserve_android_empty_cells(output, android, trace=trace)
    return trace.finish(output, label) if trace is not None else output
