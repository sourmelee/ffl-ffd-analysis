"""Character family: Android ``fldchr`` sheets against Mobile ``chpk`` sheets, pose by pose.

Uses the Character Workshop native census for frame rectangles and owners.
Every native frame is content-cropped, brought to Mobile scale (Android by 2x2
pooling) and bottom-centred on a 24 x 32 canvas. Sheet similarity is the mean,
over one sheet's poses, of the best pose IoU minus blurred colour distance
against the other sheet. Owner evidence: party ``boot job + chara_set member``
(measured 99% identical art on approved pairs), shared ``map + NPC/event`` (74%),
same id and palette (approved recipes keep them 93% / 95% of the time).
"""
import json
import re
from collections import defaultdict
from pathlib import Path, PureWindowsPath

import numpy as np

FAMILY = "character"
CW, CH = 24, 32
DEFAULT_CENSUS = Path(__file__).resolve().parents[2] / "local/character_workshop_native_census_2026-12-11.json"


def read_census(path):
    """Compact index of the census (frames, owners, provenance), streaming when ijson is available."""
    path = Path(path)
    try:
        import ijson
        with path.open("rb") as f:
            assets = list(_compact(a) for a in ijson.items(f, "assets.item"))
    except ImportError:
        assets = [_compact(a) for a in json.loads(path.read_text(encoding="utf-8"))["assets"]]
    return assets


def _compact(a):
    p, layout = a["provenance"], a["layout"]
    owners = [str(o) for r in (layout.get("native") or {}).get("records", []) for o in (r.get("owners") or [])]
    return {"id": a["id"], "platform": p["platform"], "member": p["member"], "slot": PureWindowsPath(p["source"]).stem,
            "entry": p.get("entry"), "palette": p.get("palette"), "exact": a["fingerprints"]["exact"],
            "owners": owners, "frames": [(int(f["index"]), [int(v) for v in f["rect"]]) for f in layout.get("frames", [])]}


def _keys(owners):
    party, events = set(), set()
    for o in owners:
        if m := re.search(r"job (\d+), chara_set member (\d+)", o):
            party.add((int(m[1]), int(m[2])))
        if m := re.search(r"map (\d+) (?:NPC|event) (\d+)", o):
            events.add((int(m[1]), int(m[2])))
    return party, events


def _pool2(x):
    h, w = x.shape[0] // 2 * 2, x.shape[1] // 2 * 2
    x = x[:h, :w].astype(np.float32)
    vis = (x[..., 3] > 0).reshape(h // 2, 2, w // 2, 2)
    rgb = (x[..., :3].reshape(h // 2, 2, w // 2, 2, 3) * vis[..., None]).sum((1, 3)) / np.maximum(vis.sum((1, 3)), 1)[..., None]
    return np.dstack([rgb, vis.any((1, 3)) * 255.0]).astype(np.uint8)


def _canvas(c):
    ys, xs = np.nonzero(c[..., 3])
    if not len(xs):
        return None
    c = c[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    out = np.zeros((CH, CW, 4), np.uint8)
    h, w = min(c.shape[0], CH), min(c.shape[1], CW)
    x = (CW - w) // 2
    out[CH - h:, x:x + w] = c[c.shape[0] - h:, :w]
    return out


class Characters:
    def __init__(self, base, sources, census=DEFAULT_CENSUS):
        from .imaging import rgba
        self.assets = [a for a in read_census(census) if a["frames"]]
        masks, cols, vis, rows = [], [], [], []
        for si, a in enumerate(self.assets):
            if a["platform"] == "android":
                sheet = rgba(base.original_image(a["member"].rsplit(".", 1)[0]))
            else:
                try:
                    from ..ports.session import slot_label
                    sheet = rgba(sources.image(slot_label(a["slot"]), "chpk.dat", a["entry"], a["palette"]))
                except Exception:
                    sheet = None
            if sheet is None:
                continue
            for fi, (x0, y0, x1, y1) in a["frames"]:
                cr = sheet[max(y0, 0):y1, max(x0, 0):x1]
                if cr.size == 0:
                    continue
                cv = _canvas(_pool2(cr) if a["platform"] == "android" else cr)
                if cv is None:
                    continue
                m = cv[..., 3] > 0
                masks.append(m.reshape(-1))
                v = m.reshape(8, 4, 6, 4).mean((1, 3))
                c = (cv[..., :3].astype(np.float32) * m[..., None]).reshape(8, 4, 6, 4, 3).sum((1, 3)) / np.maximum(m.reshape(8, 4, 6, 4).sum((1, 3)), 1)[..., None]
                cols.append(c); vis.append(v); rows.append((si, fi))
        self.M = np.array(masks, np.float32)
        self.COL, self.VIS = np.array(cols, np.float32), np.array(vis, np.float32)
        self.rows_of = defaultdict(list)
        for r, (si, fi) in enumerate(rows):
            self.rows_of[si].append(r)
        self.android = [i for i, a in enumerate(self.assets) if a["platform"] == "android" and i in self.rows_of]
        self.mobile = [i for i, a in enumerate(self.assets) if a["platform"] == "mobile" and i in self.rows_of]
        self.keys = {i: _keys(a["owners"]) for i, a in enumerate(self.assets)}
        self.targets = sorted({self.assets[i]["member"].rsplit(".", 1)[0] for i in self.android})
        self.by_stem = {self.assets[i]["member"].rsplit(".", 1)[0]: i for i in self.android}

    def _pose_score(self, a, m):
        ra, rm = self.rows_of[a], self.rows_of[m]
        A, B = self.M[ra], self.M[rm]
        inter = A @ B.T
        iou = inter / (A.sum(1)[:, None] + B.sum(1)[None] - inter + 1e-6)
        both = (self.VIS[ra][:, None] > 0.3) & (self.VIS[rm][None] > 0.3)
        d = np.abs(self.COL[ra][:, None] - self.COL[rm][None]).mean(-1)
        col = (d * both).sum((-1, -2)) / np.maximum(both.sum((-1, -2)), 1)
        return float((iou - col / 255).max(1).mean())

    def match(self, stem, shortlist=25):
        a = self.by_stem[stem]
        A = self.assets[a]
        tid, var = map(int, re.match(r"fldchr(\d+)_(\d+)", stem).groups())
        party, events = self.keys[a]
        # shape-only shortlist via mean best IoU, plus every owner-key and same-id sheet
        ra = self.rows_of[a]
        Am = self.M[ra]
        quick = []
        for m in self.mobile:
            B = self.M[self.rows_of[m]]
            inter = Am @ B.T
            quick.append(((inter / (Am.sum(1)[:, None] + B.sum(1)[None] - inter + 1e-6)).max(1).mean(), m))
        quick.sort(reverse=True)
        pool = {m for _, m in quick[:shortlist]}
        for m in self.mobile:
            mp, me = self.keys[m]
            if (party & mp) or (events & me) or self.assets[m]["entry"] == tid:
                pool.add(m)
        cands = []
        for m in pool:
            M = self.assets[m]
            mp, me = self.keys[m]
            ev = (["party job/member"] if party & mp else []) + (["map event"] if events & me else [])
            if M["entry"] == tid:
                ev.append("same id")
                if M["palette"] == var:
                    ev.append("same palette")
            cands.append({"pack": "chpk.dat", "slot": M["slot"], "entry": M["entry"], "palette": M["palette"],
                          "pose_score": round(self._pose_score(a, m), 4), "exact_art": M["exact"], "evidence": ev})
        cands = rank(cands)
        seen, out = set(), []
        for c in cands:                      # identical art in several chapters counts once
            if c["exact_art"] in seen:
                continue
            seen.add(c["exact_art"])
            out.append(c)
        return {"family": FAMILY, "id": tid, "variant": var, "poses": len(ra), "candidates": out[:10]}


WEIGHT = {"party job/member": 3.0, "same palette": 1.0, "same id": 1.0, "map event": 0.5}


def rank(cands):
    return sorted(cands, key=lambda c: -(sum(WEIGHT.get(e, 0) for e in c["evidence"]) + c["pose_score"]))


def tier(row):
    c = row["candidates"]
    if not c:
        return "none", None
    best = c[0]
    ev = set(best["evidence"])
    if "party job/member" in ev or {"same id", "same palette"} <= ev:
        return "high", best
    if "same id" in ev:
        return "remap", best
    if "map event" in ev and best["pose_score"] >= 0.6:
        return "map event", best
    return "look-alike", best
