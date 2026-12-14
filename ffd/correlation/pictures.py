"""Picture family: Android effect/field/UI/standalone textures against every Mobile picture.

Whole Mobile pictures (all slots and palettes, integer scales 1-4) are anchored
by any matching connected component, so multi-part pictures inside Android
atlases are found too. Evidence: exact (shape >= 0.99, colour <= 3),
same index (entry number = Android stem number in the matching pack), shape,
and coverage of the Android atlas's visible pixels.
"""
import re
from collections import defaultdict

import numpy as np

from .imaging import bbox, crop, digest, rgba, up

FAMILY = "picture"
PACKS = ("bip.dat#1", "bip.dat#2", "img_etc.dat", "feimg.dat", "chpk.dat")
INDEX_PACK = {"efcimg1": "bip.dat#1", "efcimg2": "bip.dat#2", "efcimg3": "img_etc.dat", "feimg": "feimg.dat"}
STEM = re.compile(r"^(efcimg[0-3]|feimg|sysimg|sys_etc_img)(\d+)?_?(\d+)?")
K = np.ones((5, 5), bool)


def _components(mask, minpx=12):
    from scipy import ndimage
    lab, _ = ndimage.label(ndimage.binary_dilation(mask, K))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        m = mask[sl] & (lab[sl] == i)
        if m.sum() < minpx:
            continue
        ys, xs = np.nonzero(m)
        out.append((sl[1].start + xs.min(), sl[0].start + ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))
    return out


class Pictures:
    def __init__(self, base, sources):
        from ..mobile.images import entry_image, iter_entries
        self.base = base
        lib = {}
        for pack in PACKS:
            for slot in sorted(sources.slots):
                data = sources.pack(slot, pack)
                if not data:
                    continue
                for entry, count, _ in iter_entries(data):
                    for palette in range(count):
                        try:
                            a = rgba(entry_image(data, entry, palette))
                        except Exception:
                            continue
                        if a is None or bbox(a) is None:
                            continue
                        c = crop(a)
                        rec = lib.setdefault((pack, digest(c)), {"pack": pack, "img": c, "where": []})
                        rec["where"].append((slot, entry, palette))
        self.items, self.index = [], defaultdict(list)
        for rec in lib.values():
            for s in (1, 2, 3, 4):
                c = up(rec["img"], s)
                it = {"pack": rec["pack"], "s": s, "c": c.astype(np.int16), "m": c[..., 3] > 0, "where": rec["where"]}
                self.items.append(it)
                for (x, y, w, h) in _components(it["m"]):
                    self.index[(w // 3, h // 3)].append((it, x, y, w, h))
        self.targets = sorted(s for s in base.stems()
                              if not re.match(r"^(mon|mc|fldchr|btlbg|snd|sndc|mpk|mpkh|msg)\d", s)
                              and base.original_image(s) is not None)

    def _lookup(self, w, h):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                yield from self.index.get((w // 3 + dx, h // 3 + dy), ())

    def match(self, stem):
        A = rgba(self.base.original_image(stem))
        if A is None or bbox(A) is None:
            return {"family": FAMILY, "candidates": [], "note": "empty or missing Android image"}
        am = A[..., 3] > 0
        H, W = am.shape
        Ai = A.astype(np.int16)
        found = {}
        for (X, Y, w, h) in _components(am):
            for it, x, y, cw, ch in self._lookup(w, h):
                if abs(cw - w) > 2 or abs(ch - h) > 2:
                    continue
                for oy in (-1, 0, 1):
                    for ox in (-1, 0, 1):
                        px, py = X - x + ox, Y - y + oy
                        ph, pw = it["m"].shape
                        key = (id(it), px, py)
                        if key in found or px < -2 or py < -2 or px + pw > W + 2 or py + ph > H + 2:
                            continue
                        x0, y0, x1, y1 = max(px, 0), max(py, 0), min(px + pw, W), min(py + ph, H)
                        pm = it["m"][y0 - py:y1 - py, x0 - px:x1 - px]
                        sm = am[y0:y1, x0:x1]
                        union = (pm | sm).sum()
                        overlap = (pm & sm).sum() / union if union else 0
                        if overlap < 0.6:
                            found[key] = None
                            continue
                        both = pm & sm
                        colour = float(np.abs(it["c"][y0 - py:y1 - py, x0 - px:x1 - px][both][:, :3] - Ai[y0:y1, x0:x1][both][:, :3]).mean())
                        found[key] = {"pack": it["pack"], "scale": it["s"], "x": int(px), "y": int(py), "w": int(pw), "h": int(ph),
                                      "iou": round(float(overlap), 3), "colour": round(colour, 1), "area": int(both.sum()),
                                      "where": [list(w_) for w_ in it["where"][:4]], "n_sources": len(it["where"])}
        hits = sorted((f for f in found.values() if f), key=lambda f: (-(f["iou"] - f["colour"] / 255), -f["area"]))
        m = STEM.match(stem)
        index_pack = INDEX_PACK.get(m[1]) if m else None
        number = int(m[2]) if m and m[2] else None
        total = int(am.sum())
        cover_exact = np.zeros_like(am)
        cover_shape = np.zeros_like(am)
        cands = []
        for f in hits:
            exact = f["iou"] >= 0.99 and f["colour"] <= 3
            same_index = f["pack"] == index_pack and any(w_[1] == number for w_ in f["where"])
            reg = np.s_[max(f["y"], 0):f["y"] + f["h"], max(f["x"], 0):f["x"] + f["w"]]
            if f["iou"] >= 0.85:
                cover_shape[reg] = True
                if exact:
                    cover_exact[reg] = True
            ev = (["exact"] if exact else []) + (["same index"] if same_index else [])
            if len(cands) < 12:
                cands.append({**f, "entry": f["where"][0][1], "palette": f["where"][0][2], "evidence": ev})
        return {"family": FAMILY, "candidates": cands, "visible": total,
                "cover_exact": round(float((cover_exact & am).sum() / total), 3),
                "cover_shape": round(float((cover_shape & am).sum() / total), 3)}


def tier(row):
    c = row["candidates"]
    if not c:
        return "none", None
    best = sorted(c, key=lambda x: (-("exact" in x["evidence"]), -("same index" in x["evidence"]), -x["iou"], x["colour"]))[0]
    if row.get("cover_exact", 0) >= 0.95:
        return "exact", best
    if "same index" in best["evidence"] and best["iou"] >= 0.8:
        return "redrawn", best
    if row.get("cover_shape", 0) >= 0.6:
        return "low", best
    return "none", best
