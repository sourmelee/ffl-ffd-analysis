"""Experimental, deterministic character palette transfer. Never invents pixel geometry.

Recipes contain explicit RGB values per *original index*, so duplicate source colors
stay independently editable. Automatic suggestions are heuristics, not recovered art.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from PIL import Image

from ..mobile.images import entry_image, variant_count


def indexed_sheet(sources, source):
    pack = sources.pack(source["slot"], "chpk.dat")
    entry, palette = int(source["entry"]), int(source.get("palette", 0))
    if pack is None or not 0 <= palette < variant_count(pack, entry):
        raise ValueError("Character sheet or palette is absent from this source")
    im = entry_image(pack, entry, palette, indexed=True)
    if im is None or im.mode != "P":
        raise ValueError("Recoloring requires an indexed Mobile character sheet")
    return im


def palette_rows(image):
    """Used (index, RGB, pixel count); zero is reserved for transparency."""
    if image.mode != "P":
        raise ValueError("Expected an indexed sheet")
    pal = image.getpalette() or []
    return [(i, tuple(pal[3*i:3*i+3]), n)
            for i, n in sorted(Counter(image.tobytes()).items()) if i != 0]


def sheet_fingerprint(image):
    return hashlib.sha256(str(image.size).encode() + image.tobytes()
                          + bytes(image.getpalette() or [])).hexdigest()


def donor_colors(image):
    """Stable opaque color bank; native indices when P, RGB order otherwise."""
    if image.mode == "P":
        return {i: rgb for i, rgb, _ in palette_rows(image)}
    colors = sorted({p[:3] for p in image.convert("RGBA").getdata() if p[3] > 0})
    if len(colors) > 255:
        raise ValueError("Donor has more than 255 visible colors; choose a pixel-art sheet")
    return dict(enumerate(colors, 1))


def suggest_mapping(source, donor, strategy="index"):
    """Index transfer for related sheets; luminance ranks for unrelated color banks.

    No semantic claim about hair/skin/clothes is made. Unmatched indices retain RGB.
    """
    rows, colors = palette_rows(source), donor_colors(donor)
    if strategy == "index":
        return {str(i): list(colors.get(i, rgb)) for i, rgb, _ in rows}
    if strategy != "luminance":
        raise ValueError("Unknown palette suggestion strategy")
    lum = lambda c: (2126*c[0] + 7152*c[1] + 722*c[2], c)
    ordered = sorted(colors.values(), key=lum)
    if not ordered:
        raise ValueError("Donor has no visible colors")
    ranked = sorted(rows, key=lambda row: (lum(row[1]), row[0]))
    return {str(i): list(ordered[round(k*(len(ordered)-1)/max(1, len(ranked)-1))])
            for k, (i, _, _) in enumerate(ranked)}


def apply_mapping(image, mapping):
    """Change palette entries, preserving every pixel index and transparent pixel."""
    out = image.copy()
    if image.mode != "P":
        raise ValueError("Expected an indexed Mobile sheet")
    pal = list(image.getpalette() or [])
    pal += [0] * (768-len(pal))
    used = {i for i, _, _ in palette_rows(image)}
    for key, rgb in mapping.items():
        i = int(key)
        if i not in used:
            raise ValueError(f"Palette index {i} is transparent or unused")
        if (not isinstance(rgb, (list, tuple)) or len(rgb) != 3
                or any(type(v) is not int or not 0 <= v <= 255 for v in rgb)):
            raise ValueError(f"Invalid RGB at palette index {i}")
        pal[3*i:3*i+3] = rgb
    out.putpalette(pal)
    out.info["transparency"] = 0
    return out


def recolor_source(sources, source, recipe):
    if recipe.get("version") != 1:
        raise ValueError("Unsupported character recolor recipe version")
    image = indexed_sheet(sources, source)
    if recipe.get("source_sha256") and recipe["source_sha256"] != sheet_fingerprint(image):
        raise ValueError("Character recolor recipe belongs to a different source sheet/palette")
    return apply_mapping(image, recipe.get("colors", {})).convert("RGBA")
