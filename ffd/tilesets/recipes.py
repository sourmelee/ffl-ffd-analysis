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
    return {tuple(recipe["target"]): key for key, recipe in recipes().items() if recipe["approved"]}


def render_recipe(key, source_provider, android, *, fill=False, trace=None):
    """Replay a recipe using verified source images, with optional Android backfill."""
    from ..maps.seam_analysis import crop_fingerprint
    from ..sprites.mobile_tile_to_android import _fill_missing_cells_from_android
    from .recipe_materials import Assembly, OPERATIONS

    recipe = recipes()[key]
    label = recipe["label"]
    if android is None or android.size != (512, 512) or crop_fingerprint(android) != recipe["android_sha256"]:
        raise RecipeUnavailable(f"{label} requires the matching original Android texture.")

    identities = recipe["sources"]
    sources = []
    for chapter, entry, palette in identities:
        image = source_provider(chapter, entry, palette)
        expected = _bundle()["native_sources"][f"{chapter}/{entry}/{palette}"]
        if image is None or image.size != (256, 256) or crop_fingerprint(image) != expected:
            raise RecipeUnavailable(f"{label} requires {chapter} CPK{entry} palette {palette}.")
        sources.append(image)

    operation = recipe["operation"]
    assembly = Assembly(sources, clear=operation == "rift")
    if trace is not None:
        def source_info(identity):
            chapter, entry, palette = identity
            if hasattr(source_provider, "describe_source"):
                return source_provider.describe_source(chapter, entry, palette)
            return {"chapter": chapter, "cpk_entry": entry, "palette": palette, "palette_kind": "native"}

        identities = [source_info(identity) for identity in identities]
        mc, variant = recipe["target"]
        trace.begin(assembly.image.copy(), {"mobile_source": identities[0],
                    "android_target": {"mc_id": mc, "variant": variant}})
        trace.context.update(recipe=key, build_note=label, binding_method="bundled_recipe", fill_variant=variant)

    if operation != "copy":
        parameters = recipe.get("parameters", {})
        if operation == "sepia":
            parameters = {"colors": _bundle()["sepia_palette"]}
        OPERATIONS[operation](assembly, android, parameters)
    output = assembly.image.resize((512, 512), Image.Resampling.NEAREST)
    if crop_fingerprint(output) != recipe["result_sha256"]:
        raise ValueError(f"{label} produced pixels that differ from its reviewed output.")

    if trace is not None:
        for tile, (action, donors) in assembly.changes.items():
            trace.recipe_cell((tile % 16, tile // 16), action,
                              [(sources[i], (t % 16, t // 16), identities[i]) for i, t in donors])
    if fill:
        output = _fill_missing_cells_from_android(output, android, trace=trace)
    return trace.finish(output, label) if trace is not None else output
