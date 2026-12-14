"""G4: Mobile-look art derived from the Android original when no Mobile source exists.

``reduce_2to1`` takes each 2 x 2 block's majority colour (opaque when at least two
pixels are opaque); ``quantise`` snaps colours to a ramp (a real Mobile palette,
or ``kmeans`` colours of the reduced art); the result is scaled back up 2x with
integer nearest-neighbour, so pixels stay on the Android canvas positions.
Partial alpha becomes hard alpha, as in Mobile art. The output is always
labelled as derived from Android art.
"""
from collections import Counter

import numpy as np
from PIL import Image

WEIGHTS = np.array([2.0, 4.0, 3.0], np.float32)   # perceptual RGB weights


def reduce_2to1(image):
    a = np.asarray(image.convert("RGBA"))
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    blocks = a[:h, :w].reshape(h // 2, 2, w // 2, 2, 4).transpose(0, 2, 1, 3, 4).reshape(h // 2, w // 2, 4, 4)
    out = np.zeros((h // 2, w // 2, 4), np.uint8)
    opaque = blocks[..., 3] >= 128
    for y, x in zip(*np.nonzero(opaque.sum(-1) >= 2)):
        colours = [tuple(blocks[y, x, i, :3]) for i in range(4) if opaque[y, x, i]]
        out[y, x, :3] = Counter(colours).most_common(1)[0][0]
        out[y, x, 3] = 255
    return out


def palette_of(image):
    a = np.asarray(image.convert("RGBA"))
    return sorted({tuple(int(v) for v in p[:3]) for p in a[a[..., 3] > 0]})


def kmeans(pixels, n, iterations=12):
    """Deterministic k-means on RGB pixels.

    Seeds: the most frequent colour, then repeatedly the colour that is far from every
    seed and not rare (distance x count^0.3, counts below 0.1% ignored), so small but
    distinct hues (a purple fringe, a gold buckle) survive the reduction.
    """
    colours, counts = np.unique(pixels, axis=0, return_counts=True)
    if len(colours) <= n:
        return [tuple(int(v) for v in c) for c in colours]
    data, weight = colours.astype(np.float32), counts.astype(np.float32)
    usable = weight >= max(1.0, 0.001 * weight.sum())
    seeds = [int(np.argmax(weight))]
    nearest = (((data - data[seeds[0]]) * WEIGHTS) ** 2).sum(-1)
    while len(seeds) < n:
        score = np.sqrt(nearest) * weight ** 0.3 * usable
        pick = int(np.argmax(score))
        if score[pick] <= 0:
            break
        seeds.append(pick)
        nearest = np.minimum(nearest, (((data - data[pick]) * WEIGHTS) ** 2).sum(-1))
    centres = data[seeds].copy()
    for _ in range(iterations):
        label = (((data[:, None] - centres[None]) * WEIGHTS) ** 2).sum(-1).argmin(1)
        for k in range(len(centres)):
            m = label == k
            if m.any():
                centres[k] = (data[m] * weight[m, None]).sum(0) / weight[m].sum()
    return sorted({tuple(int(round(v)) for v in c) for c in centres})


def fit_error(pixels, palette):
    """Mean weighted distance (0..~255) from pixels to their nearest ramp colour."""
    if not len(pixels) or not palette:
        return 255.0
    p = np.asarray(palette, np.float32)
    d = np.sqrt((((pixels.astype(np.float32)[:, None] - p[None]) * WEIGHTS) ** 2).sum(-1) / WEIGHTS.dot(WEIGHTS) * 3)
    return float(d.min(1).mean())


def quantise(small, palette):
    out = small.copy()
    vis = out[..., 3] > 0
    if vis.any() and palette:
        p = np.asarray(palette, np.float32)
        px = out[vis][:, :3].astype(np.float32)
        out[vis, :3] = p[(((px[:, None] - p[None]) * WEIGHTS) ** 2).sum(-1).argmin(1)].astype(np.uint8)
    return out


def derive(android, palette=None, colours=16):
    """Android image -> Mobile-look image of the same size (reduced, quantised, re-expanded 2x)."""
    small = reduce_2to1(android)
    vis = small[..., 3] > 0
    ramp = palette or kmeans(small[vis][:, :3], colours) if vis.any() else []
    small = quantise(small, ramp)
    big = np.repeat(np.repeat(small, 2, 0), 2, 1)
    canvas = np.zeros((android.height, android.width, 4), np.uint8)
    canvas[:big.shape[0], :big.shape[1]] = big
    return Image.fromarray(canvas, "RGBA"), ramp


def derived_image(item, base, sources):
    """Converter hook for ``source = {"derive": "android", "stem": ..., "ramp": {...} | None, "colours": n}``."""
    s = item.source
    android = base.original_image(s["stem"])
    if android is None:
        raise LookupError(f"{s['stem']}: Android original not loaded")
    palette = None
    ramp = s.get("ramp")
    if ramp:
        im = sources.image(ramp["slot"], ramp["pack"], int(ramp["entry"]), int(ramp.get("palette", 0)))
        if im is None:
            raise LookupError(f"{ramp['slot']}: no ramp picture {ramp['pack']} {ramp['entry']}")
        palette = palette_of(im)
    image, _ = derive(android, palette, int(s.get("colours", 16)))
    return image
