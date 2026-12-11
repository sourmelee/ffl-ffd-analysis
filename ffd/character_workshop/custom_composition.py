"""Replay versioned RGBA compositions from separately authored custom PNGs."""
import io
from pathlib import Path

from PIL import Image, ImageDraw

from .core import digest

CUSTOM_RECIPE = "fforacle.character_workshop.custom_composition/1"


def _read_sources(recipe, directory):
    directory = Path(directory).resolve()
    images = {}
    for key, source in recipe["sources"].items():
        path = (directory / source["file"]).resolve()
        if (source.get("namespace") != "custom" or not path.is_relative_to(directory)
                or path.suffix.casefold() != ".png"):
            raise ValueError("Recipes require custom PNG sources inside the recipe folder")
        blob = path.read_bytes()
        if digest(blob) != source.get("sha256"):
            raise ValueError(f"{key}: source file changed")
        with Image.open(io.BytesIO(blob)) as image:
            if image.format != "PNG" or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Custom sources must be single-image PNGs")
            images[key] = image.copy()
    return images


def _index_colors(crop, rgba, palette):
    if not palette:
        return
    if crop.mode != "P":
        raise ValueError("Indexed palette changes require an indexed source")
    colors = {}
    for key, rgb in palette.items():
        if (not key.isdecimal() or not 0 <= int(key) <= 255 or len(rgb) != 3
                or any(type(c) is not int or not 0 <= c <= 255 for c in rgb)):
            raise ValueError("Indexed color changes require indices 0–255 and RGB byte triples")
        index = int(key)
        if index in colors:
            raise ValueError("Duplicate palette index")
        colors[index] = tuple(rgb)
    rgba.putdata([colors[index] + (pixel[3],) if pixel[3] and index in colors else pixel
                  for index, pixel in zip(crop.getdata(), rgba.getdata())])


def _render_layer(sheet, spec):
    rect = spec["crop"]
    if (len(rect) != 4 or any(type(v) is not int for v in rect)
            or not 0 <= rect[0] < rect[2] <= sheet.width
            or not 0 <= rect[1] < rect[3] <= sheet.height):
        raise ValueError("Layer crop lies outside the source")
    crop = sheet.crop(tuple(rect))
    rgba = crop.convert("RGBA")
    _index_colors(crop, rgba, spec.get("index_rgb", {}))
    if "mask_runs" in spec:
        mask = Image.new("L", rgba.size)
        draw = ImageDraw.Draw(mask)
        for y, x, length in spec["mask_runs"]:
            if (any(type(v) is not int for v in (x, y, length))
                    or not (0 <= y < rgba.height and 0 <= x < x+length <= rgba.width)):
                raise ValueError("Layer mask lies outside the crop")
            draw.line((x, y, x+length-1, y), fill=255)
        rgba = Image.composite(rgba, Image.new("RGBA", rgba.size), mask)
    scale = spec.get("scale", 1)
    if type(scale) is not int or not 1 <= scale <= 4:
        raise ValueError("Scale must be an integer from 1 to 4")
    return rgba.resize((scale*rgba.width, scale*rgba.height), Image.Resampling.NEAREST) if scale != 1 else rgba


def render_custom(recipe, directory):
    """Draw ordered layers without modifying PNGs or authorizing runtime output."""
    if recipe.get("schema") != CUSTOM_RECIPE or recipe.get("target") != "custom_rgba":
        raise ValueError("Choose a custom RGBA composition recipe")
    size = recipe["size"]
    if len(size) != 2 or any(type(v) is not int or not 1 <= v <= 4096 for v in size):
        raise ValueError("Output dimensions must be in 1–4096 pixels")
    images = _read_sources(recipe, directory)
    canvas = Image.new("RGBA", size)
    for layer in recipe["layers"]:
        part = _render_layer(images[layer["source"]], layer)
        x, y = layer["offset"]
        if (type(x) is not int or type(y) is not int or not 0 <= x <= canvas.width-part.width
                or not 0 <= y <= canvas.height-part.height):
            raise ValueError("Layer placement lies outside the canvas")
        canvas.alpha_composite(part, (x, y))
    return canvas
