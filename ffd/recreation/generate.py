"""Draft-recipe generators fed by the correlation atlas. Every draft is disabled and labelled."""
import json
from pathlib import Path

import numpy as np

from .derive import fit_error, palette_of, reduce_2to1

ROOT = Path(__file__).resolve().parents[2]
ATLAS = ROOT / "local/correlation/atlas.json"
STRONG = {"monster": {"high", "remap"}, "tileset": {"exact", "same id", "covered"},
          "picture": {"exact", "redrawn"}, "character": {"high", "remap"}}
TAG = "[recreation G4]"


def missing(family, atlas_path=ATLAS):
    """Targets with no strong Mobile source, no approved or reviewed recipe, not kept as Android in review."""
    from .review_loop import rejected_targets
    fam = json.loads(Path(atlas_path).read_text(encoding="utf-8"))["families"][family]["targets"]
    skip = rejected_targets()
    return sorted(k for k, v in fam.items()
                  if v["tier"] not in STRONG[family] and k not in skip
                  and not (v["known"] and v["known"]["status"] in ("approved", "reviewed")))


def ramp_library(sources, packs=("ene.dat",)):
    """Every distinct Mobile palette (as an RGB set) with one source reference."""
    from ..mobile.images import entry_image, iter_entries
    seen = {}
    for pack in packs:
        for slot in sorted(sources.slots):
            data = sources.pack(slot, pack)
            if not data:
                continue
            for entry, count, _ in iter_entries(data):
                for palette in range(count):
                    try:
                        im = entry_image(data, entry, palette)
                    except Exception:
                        continue
                    if im is None:
                        continue
                    colours = tuple(palette_of(im))
                    if 4 <= len(colours) <= 64 and colours not in seen:
                        seen[colours] = {"slot": slot, "pack": pack, "entry": entry, "palette": palette}
    return [(list(c), ref) for c, ref in seen.items()]


def choose_ramp(android, ramps, threshold=16.0):
    """Closest Mobile palette for the reduced Android art, fitted on 32 frequency-weighted
    representative colours (k-means), or (None, error) when no palette is within ``threshold``."""
    from .derive import WEIGHTS, kmeans
    small = reduce_2to1(android)
    px = small[small[..., 3] > 0][:, :3]
    if not len(px):
        return None, None
    reps = np.asarray(kmeans(px, 32), np.float32)
    label = (((px[:, None].astype(np.float32) - reps[None]) * WEIGHTS) ** 2).sum(-1).argmin(1)
    weight = np.bincount(label, minlength=len(reps)).astype(np.float32)
    weight /= weight.sum()
    best, best_ref = 255.0, None
    scale = WEIGHTS.dot(WEIGHTS) / 3
    for colours, ref in ramps:
        p = np.asarray(colours, np.float32)
        d = np.sqrt((((reps[:, None] - p[None]) * WEIGHTS) ** 2).sum(-1) / scale).min(1)
        err = float((d * weight).sum())
        if err < best:
            best, best_ref = err, ref
    return (best_ref, round(best, 1)) if best <= threshold else (None, round(best, 1))


def derived_item(stem, kind, target, ramp, error, colours=16):
    source = {"derive": "android", "stem": stem, "colours": colours}
    if ramp:
        source["ramp"] = ramp
        source["slot"] = ramp["slot"]
    how = (f"ramp from {ramp['slot']} {ramp['pack']} {ramp['entry']} palette {ramp['palette']} (fit {error}/255)"
           if ramp else f"{colours} colours by k-means (closest Mobile palette fit {error}/255)")
    return {"id": f"g4-{stem}", "enabled": False, "kind": kind, "source": source, "target": target,
            "options": {"logical": "original", "container": "auto", "filter": "auto"},
            "note": f"{TAG} No Mobile source in the dumped chapters. Derived from the Android art: 2:1 block reduction, hard alpha, {how}, re-expanded 2x."}
