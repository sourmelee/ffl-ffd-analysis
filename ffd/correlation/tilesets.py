"""Tileset family: every occupied 32 px cell of an Android ``mc`` sheet against every Mobile chip at 2x.

Per cell, the nearest chips by an 8x8 premultiplied feature are re-ranked by
shape+colour score and a luminance-structure correlation; cells whose best
chip passes both (score >= 0.85, r >= 0.6) vote for their source sheets.
Sheet candidates carry coverage, exact-cell and native-layout fractions.
"""
import re
from collections import Counter, defaultdict

import numpy as np

from .imaging import blur3, rgba, up

FAMILY = "tileset"
STEM = re.compile(r"mc(\d+)_(\d+)$")
LUMA = np.array([.299, .587, .114], np.float32)


def _score(T, C):
    ta, ca = T[..., 3] > 0, C[..., 3] > 0
    union = (ta | ca).sum()
    if not union:
        return 1.0
    both = ta & ca
    if not both.any():
        return 0.0
    mad = float(np.abs(blur3(T[..., :3] * ta[..., None])[both] - blur3(C[..., :3] * ca[..., None])[both]).mean())
    return float(both.sum() / union - mad / 255)


def _corr(T, C):
    ta, ca = T[..., 3] > 0, C[..., 3] > 0
    both = ta & ca
    if both.sum() < 24:
        return 0.0
    L = lambda X, m: blur3((X[..., :3].astype(np.float32) @ LUMA)[..., None] * m[..., None])[..., 0]
    x, y = L(T, ta)[both], L(C, ca)[both]
    if x.std() < 3 and y.std() < 3:
        return 1.0
    if x.std() < 3 or y.std() < 3:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def _feat(a):
    f = a.astype(np.float32)
    f[..., :3] *= f[..., 3:4] / 255
    n = a.shape[0] // 8
    return f.reshape(8, n, 8, n, 4).mean((1, 3)).reshape(-1) / 255


class Tilesets:
    def __init__(self, base, sources):
        self.base = base
        chips, where, index = [], [], {}
        for slot in sorted(sources.slots):
            for cpk, npal in sources.tilesets(slot):
                for pal in range(npal):
                    try:
                        im = sources.tileset(slot, cpk, pal)
                    except Exception:
                        continue
                    if im is None:
                        continue
                    a = rgba(im)
                    gw = a.shape[1] // 16
                    for r in range(a.shape[0] // 16):
                        for c in range(gw):
                            ch = a[r * 16:(r + 1) * 16, c * 16:(c + 1) * 16]
                            if not ch[..., 3].any():
                                continue
                            k = ch.tobytes()
                            if k not in index:
                                index[k] = len(chips)
                                chips.append(ch)
                                where.append([])
                            where[index[k]].append((slot, cpk, pal, r * gw + c))
        self.chips = np.stack(chips)
        self.where = where
        self.feat = np.stack([_feat(c) for c in self.chips])
        self.fnorm = (self.feat ** 2).sum(1)
        self.targets = sorted(s for s in base.stems() if STEM.match(s))

    def match(self, stem, k=24):
        mc, variant = map(int, STEM.match(stem).groups())
        A = rgba(self.base.original_image(stem))
        if A is None:
            return {"family": FAMILY, "candidates": [], "note": "missing Android sheet"}
        gw = A.shape[1] // 32
        cells = [(r, c) for r in range(A.shape[0] // 32) for c in range(gw) if A[r * 32:(r + 1) * 32, c * 32:(c + 1) * 32, 3].any()]
        if not cells:
            return {"family": FAMILY, "candidates": [], "occupied": 0, "note": "empty Android sheet"}
        Q = np.stack([_feat(A[r * 32:(r + 1) * 32, c * 32:(c + 1) * 32]) for r, c in cells])
        D = (Q ** 2).sum(1)[:, None] - 2 * Q @ self.feat.T + self.fnorm[None]
        top = np.argpartition(D, k, axis=1)[:, :k]
        votes, exact, native = Counter(), Counter(), Counter()
        cell_best = {}
        for i, (r, c) in enumerate(cells):
            T = A[r * 32:(r + 1) * 32, c * 32:(c + 1) * 32]
            best = max(((_score(T, up(self.chips[j], 2)), int(j)) for j in top[i]), key=lambda x: x[0])
            s, j = best
            if s < 0.85 or _corr(T, up(self.chips[j], 2)) < 0.6:
                continue
            tile = r * gw + c
            cell_best[tile] = (j, round(s, 3))
            is_exact = np.array_equal(up(self.chips[j], 2), T)
            for slot, cpk, pal, idx in {tuple(w) for w in self.where[j]}:
                votes[(slot, cpk, pal)] += 1
                exact[(slot, cpk, pal)] += is_exact
                native[(slot, cpk, pal)] += idx == tile
        n = len(cells)
        cands = []
        for (slot, cpk, pal), v in votes.most_common(10):
            ev = (["same id"] if cpk == mc else []) + (["same palette"] if cpk == mc and pal == variant else [])
            cands.append({"pack": "cpk", "slot": slot, "entry": cpk, "palette": pal, "coverage": round(v / n, 3),
                          "exact": round(exact[(slot, cpk, pal)] / n, 3), "native_layout": round(native[(slot, cpk, pal)] / n, 3),
                          "evidence": ev})
        return {"family": FAMILY, "mc": mc, "variant": variant, "occupied": n, "matched_cells": len(cell_best),
                "candidates": cands}


def tier(row):
    """same id (Mobile CPK = mc id) with any supported cell wins; else the best-covered sheet.
    Measured 2026-12-14 on 84 approved tilesets: 65 correct entries (77%); the rest are
    genealogy recipes built from other CPKs."""
    c = row["candidates"]
    if not c:
        return "none", None
    same = [x for x in c if "same id" in x["evidence"]]
    if same:
        best = max(same, key=lambda x: ("same palette" in x["evidence"], x["coverage"]))
        return ("exact" if best["exact"] >= 0.95 else "same id"), best
    best = max(c, key=lambda x: (x["coverage"], x["native_layout"]))
    return ("covered" if best["coverage"] >= 0.3 else "low"), best
