"""Retail-only field effects. Layouts follow Android field records 28 and 42."""
from __future__ import annotations

from hashlib import sha256

import numpy as np
from PIL import Image

from ..mobile.images import entry_image
from ..ports.character_recolor import sheet_fingerprint
from ..ports.model import target_stem


def _donor(sources, slot, spec):
    pack = sources.pack(slot, spec["pack"])
    image = entry_image(pack, spec["entry"], spec["palette"], indexed=True) if pack else None
    if image is None or image.mode != "P" or sheet_fingerprint(image) != spec["sheet_sha256"]:
        raise ValueError(f"Missing or changed Mobile donor {spec['pack']} entry {spec['entry']}")
    return image


def _paint(indices, ramp):
    """Map original indices or shade bands to recipe RGBA. Zero stays transparent."""
    colors = [bytes.fromhex(c) for c in ramp]
    if any(len(c) != 4 for c in colors) or indices.max() > len(colors):
        raise ValueError("Incomplete field effect palette")
    table = np.array([(0, 0, 0, 0)] + [tuple(c) for c in colors], dtype=np.uint8)
    return Image.fromarray(table[indices])


def _double(image):
    return image.resize((2 * image.width, 2 * image.height), Image.Resampling.NEAREST)


def _bubbles(donor, original, ramps):
    # Contract the center without resampling the highlight. Close the small
    # bubble's rim with the donor's light blue index along the four diagonals.
    large = np.asarray(donor)[:12, :12]
    small = np.delete(np.delete(large, [6, 7], axis=0), [6, 7], axis=1)
    y, x = np.indices(small.shape)
    small[(small == 0) & (abs(2*x - 9) + abs(2*y - 9) <= 12)] = 1
    strip = Image.new("RGBA", (48, 16))
    for (x, y), cell, ramp in zip(((2, 2), (19, 3), (35, 3)), (large, small, small), ramps, strict=True):
        strip.paste(_paint(cell, ramp), (x, y))
    # Keep the transparent separator at x=95 and the full 32x32 Android
    # block at x=96..127, including its variant-specific alpha. Record 28
    # samples the block directly and at x=129 (clamped to the last column).
    canvas = original.copy()
    canvas.paste(_double(strip).crop((0, 0, 95, 32)))
    return canvas


def _scale2x(a):
    padded = np.pad(a, 1)
    top, bottom = padded[:-2, 1:-1], padded[2:, 1:-1]
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]
    corner = (top != bottom) & (left != right)
    out = np.empty((2 * a.shape[0], 2 * a.shape[1]), dtype=a.dtype)
    for y, row in enumerate((top, bottom)):
        for x, col in enumerate((left, right)):
            out[y::2, x::2] = np.where(corner & (row == col), row, a)
    return out


def _smoke(donor):
    # Merge the two lower ink levels before smoothing the silhouette.
    bands = np.take(np.array([0, 1, 1, 2], dtype=np.uint8), np.asarray(donor)[:36, :40])
    for _ in range(3):
        bands = _scale2x(bands)

    def centers(src, dst):
        return (2 * np.arange(dst) + 1) * src // (2 * dst)

    return bands[np.ix_(centers(bands.shape[0], 57), centers(bands.shape[1], 59))]


def _crystal(donor, smoke, ramps):
    core = np.asarray(donor)[:, 1:15]
    scaled = np.repeat(np.repeat(core, 2, axis=0), 2, axis=1)
    shards = np.digitize(scaled, [1, 4, 10])
    y, x = np.indices(scaled.shape)
    # Three bands at 10% and 20% inset, clipped to the crystal silhouette.
    inset = np.minimum(np.minimum(x, 27-x) * 48, np.minimum(y, 47-y) * 28)
    glow = np.where(scaled, 1 + inset * 10 // (28 * 48), 0).clip(max=3)

    # Rebuild the Mobile layout, then fit each component independently.
    # Whole-sheet scaling lets crystal pixels leak into the smoke and shards.
    sheet = Image.new("RGBA", (256, 64))
    sheet.paste(_paint(scaled, ramps["blue"]), (0, 0))
    sheet.paste(_paint(scaled, ramps["silver"]), (166, 0))
    pieces = _paint(shards, ramps["shards"])
    for start, end, dest in ((0, 9, 30), (9, 18, 43), (18, 28, 58)):
        sheet.paste(pieces.crop((start, 0, end, 48)), (dest, 0))
    sheet.paste(_paint(glow, ramps["glow"]), (73, 4))
    sheet.paste(_paint(_smoke(smoke), ramps["smoke"]), (107, 2))

    canvas = Image.new("RGBA", (512, 128))
    # Source column interval, Android x, width and height in record 42.
    for left, right, dest, width, height in (
        (0, 29, 0, 48, 96), (30, 42, 48, 32, 96), (43, 57, 80, 32, 96),
        (58, 72, 112, 32, 96), (73, 106, 144, 64, 112),
        (107, 166, 208, 128, 128), (166, 194, 336, 48, 96),
    ):
        component = _double(sheet.crop((left, 0, right, height // 2)))
        canvas.paste(component.resize((width, height), Image.Resampling.NEAREST), (dest, 0))
    return canvas


def render_effect(item, sources, base, stem):
    """Return canvas and primary donor. Refuse retargeting or changed retail inputs."""
    spec = item.source
    style = spec["field_effect"]
    allowed = {"bubbles-v1": ("fldchr198_0", "fldchr198_1", "fldchr198_2"),
               "crystal-v1": ("fldchr193_0",)}
    if (item.kind != "character" or item.target.get("mode") != "replace"
            or stem != target_stem(item) or stem not in allowed.get(style, ())):
        raise ValueError("Unsupported field effect layout or target")
    raw = base.original_raw(stem)
    if not raw or sha256(raw).hexdigest() != spec["android_sha256"]:
        raise ValueError(f"Missing or changed Android original for {stem}")
    anm = base.original_raw("field_anm")
    if not anm or sha256(anm).hexdigest() != spec["animation_sha256"]:
        raise ValueError("Missing or changed Android field animation records")
    donor = _donor(sources, spec["slot"], spec)
    ramps = item.options["ramps"]
    if style == "bubbles-v1":
        original = base.original_image(stem)
        if original is None or original.size != (128, 32):
            raise ValueError("Expected 128 by 32 Android bubble sheet")
        return _bubbles(donor, original, ramps), donor
    smoke = _donor(sources, spec["slot"], spec["smoke"])
    return _crystal(donor, smoke, ramps), donor
