"""Apply explicit RGB replacements without changing the source alpha."""

from PIL import Image, ImageColor


def replace_rgb(image, palette_map, keep=()):
    if not palette_map:
        return image
    image = image.convert("RGBA")
    replacements = {
        ImageColor.getcolor(old, "RGB"): ImageColor.getcolor(new, "RGB")
        for old, new in palette_map.items()
    }
    result = Image.new("RGBA", image.size)
    pixels = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
    result.putdata([(*replacements.get((r, g, b), (r, g, b)), a) if a else (r, g, b, a)
                    for r, g, b, a in pixels])
    for x, y, width, height in keep:
        box = (x, y, x + width, y + height)
        result.paste(image.crop(box), box)
    return result
