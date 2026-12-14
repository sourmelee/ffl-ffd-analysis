"""Monster family: Android ``mon{model}_{variant}`` against every Mobile ``ene.dat`` sprite.

Mobile art is placed at 2x (integer nearest) by the convention measured on the
approved recipes: centred on the Android sprite, bottom 0-1 px below it.
Evidence: id convention (entry == model), palette convention (palette ==
variant), silhouette IoU at the convention and at the best nearby offset,
blurred colour distance, and reskins (identical Android silhouettes across
models).
"""
import re
from collections import defaultdict

import numpy as np

from .imaging import bbox, colour_distance, crop, digest, iou, place, rgba, up

STEM = re.compile(r"mon(\d+)_(\d+)$")
FAMILY = "monster"


class Monsters:
    def __init__(self, base, sources):
        from ..mobile.images import entry_image, iter_entries
        self.base = base
        self.lib = {}                        # digest of 2x crop -> sprite record
        for slot in sorted(sources.slots):
            pack = sources.pack(slot, "ene.dat")
            if not pack:
                continue
            for entry, count, _ in iter_entries(pack):
                for palette in range(count):
                    try:
                        a = rgba(entry_image(pack, entry, palette))
                    except Exception:
                        continue
                    c = crop(a) if a is not None and bbox(a) else None
                    if c is None:
                        continue
                    c2 = up(c, 2)
                    key = digest(c2)
                    rec = self.lib.setdefault(key, {"entry": entry, "palette": palette, "img": c2,
                                                   "mask": c2[..., 3] > 0, "slots": []})
                    rec["slots"].append(slot)
        self.shapes = defaultdict(list)
        for key, rec in self.lib.items():
            self.shapes[digest(rec["mask"].astype(np.uint8))].append(key)
        self.targets = sorted(s for s in base.stems() if STEM.match(s))
        self._alpha = {}

    def _android(self, stem):
        return rgba(self.base.original_image(stem))

    def reskins(self):
        """Android models whose variant-0 silhouette is identical to another model's."""
        groups = defaultdict(set)
        for stem in self.targets:
            a = self._android(stem)
            if a is not None and bbox(a):
                groups[digest((crop(a)[..., 3] > 0).astype(np.uint8))].add(int(STEM.match(stem)[1]))
        links = {}
        for models in groups.values():
            for m in models:
                links.setdefault(m, set()).update(models - {m})
        return links

    def match(self, stem, reskin_links=None, top=5):
        model, variant = map(int, STEM.match(stem).groups())
        A = self._android(stem)
        ab = bbox(A) if A is not None else None
        if ab is None:
            return {"family": FAMILY, "candidates": [], "note": "empty Android sheet"}
        am = A[..., 3] > 0
        bw, bh = ab[2] - ab[0], ab[3] - ab[1]
        scored = []
        for keys in self.shapes.values():
            rec = self.lib[keys[0]]
            h, w = rec["mask"].shape
            if not (0.7 <= w / bw <= 1.43 and 0.7 <= h / bh <= 1.43):
                continue
            x, y = int(round((ab[0] + ab[2]) / 2 - w / 2)), ab[3] + 1 - h
            scored.append((iou(am, place(rec["mask"][..., None].astype(np.uint8), am.shape + (1,), x, y)[..., 0] > 0), keys, (x, y)))
        scored.sort(key=lambda s: -s[0])
        linked = (reskin_links or {}).get(model, set())
        out = []
        for conv, keys, (x, y) in scored[:top] + [s for s in scored[top:] if self.lib[s[1][0]]["entry"] in linked | {model}]:
            mask = self.lib[keys[0]]["mask"][..., None].astype(np.uint8)
            fit, d = conv, (0, 0)
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    if dx or dy:
                        v = iou(am, place(mask, am.shape + (1,), x + dx, y + dy)[..., 0] > 0)
                        if v > fit:
                            fit, d = v, (dx, dy)
            for key in keys:
                rec = self.lib[key]
                ev = []
                if rec["entry"] == model:
                    ev.append("same id")
                    if rec["palette"] == variant:
                        ev.append("same palette")
                if rec["entry"] in linked:
                    ev.append("android reskin")
                out.append({"pack": "ene.dat", "entry": rec["entry"], "palette": rec["palette"], "slots": sorted(set(rec["slots"])),
                            "iou": round(conv, 4), "fit": round(fit, 4), "fit_offset": list(d), "xy": [x, y],
                            "colour": round(colour_distance(A, place(rec["img"], A.shape, x, y)), 2), "evidence": ev})
        return {"family": FAMILY, "model": model, "variant": variant,
                "candidates": rank({"candidates": out})[:12]}


def tier(row):
    """Tier of the best candidate: high (same model and palette), remap (right model, needs a
    recolour), low (silhouette only), none. Calibrated on approved recipes; see calibrate.py."""
    if not row["candidates"]:
        return "none", None
    best = rank(row)[0]
    ev = set(best["evidence"])
    if {"same id", "same palette"} <= ev and best["fit"] >= 0.75:
        return "high", best
    if ("same id" in ev or "android reskin" in ev) and best["fit"] >= 0.6:
        return "remap", best          # right model; Mobile lacks this variant's palette (recolour needed)
    return ("low" if best["fit"] >= 0.6 else "none"), best


def rank(row):
    """Evidence first (same id, same palette, reskin), then silhouette, then colour."""
    def key(c):
        ev = set(c["evidence"])
        return (-(("same id" in ev) * 2 + ("same palette" in ev) + ("android reskin" in ev)), -round(c["fit"], 2), c["colour"])
    return sorted(row["candidates"], key=key)
