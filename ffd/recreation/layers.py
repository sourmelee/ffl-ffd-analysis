"""M3: index-role layer decomposition of Mobile party sprites (recreation kit).

Mobile party sprites are indexed drawings. Battle job sheets (112 x 48, chpk
entries 5, 30-49, 123-146) share one index map across eight member palettes;
field sheets (80 x 144, entries 13-20) are one drawing and palette per member.
A *layer* is the set of pixels whose palette index carries a given *role*, so
layers are complete regions of the original drawing, never contrast fragments.

Roles (``ROLES``) are assigned per sheet and index. ``suggest`` pre-seeds them:

* ``outline`` - colour is near-black for every bound member (HIGH)
* ``skin``    - colour is a skin tone for every bound member (MEDIUM)
* ``hair``    - member-varying colour that recurs, per member, on that member's
  other job sheets within ``tol``, or sits mostly in the head rows of each
  battle cell (LOW: hats and robes can match either test)
* ``accent``  - member-varying colour specific to this job (MEDIUM)
* ``outfit``  - colour shared by every bound member (HIGH on battle sheets)

Exact recurrence of member colours across jobs was tested first and fails
(skin and hair are retouched per job by 1-16 levels), hence the tolerance.
Suggestions are only a starting point: the label page written by
``tools/recreation.py layers-page`` lets the reviewer set every role, and saved
labels (``DEFAULT_LABELS``) always win over suggestions.
"""
from collections import defaultdict
import colorsys
import hashlib
import json
from pathlib import Path
import re

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "fforacle.recreation.layer_labels/1"
DEFAULT_LABELS = ROOT / "local/recreation/layer_labels.json"
DEFAULT_BINDINGS = ROOT / "local/recreation/party_bindings.json"
ROLES = ("outline", "skin", "eyes", "hair", "outfit", "accent", "prop")
GROUPS = {"body": ("outline", "skin", "eyes"), "identity": ("hair",), "outfit": ("outfit", "accent"), "prop": ("prop",)}
BATTLE = (112, 48)
FIELD = (80, 144)


def _palette(image):
    return np.array(image.getpalette()[:768], np.int32).reshape(256, 3)


def bindings(assets):
    """Party bindings from census assets (``owners`` lists): battle entry -> members, field entry -> member, battle entry -> job."""
    battle, field, jobs = defaultdict(set), {}, {}
    for a in assets:
        if a.get("platform") != "mobile" or a.get("member") not in (None, "chpk.dat"):
            continue
        for o in a.get("owners", ()):
            if m := re.search(r"job (\d+), chara_set member (\d+)", o):
                if int(m[2]) == a["palette"]:
                    battle[a["entry"]].add(int(m[2]))
                    jobs.setdefault(a["entry"], int(m[1]))
            elif (m := re.fullmatch(r"chara_set member (\d+)", o)) and a["palette"] == 0 and tuple(a.get("size") or FIELD) == FIELD:
                field.setdefault(a["entry"], int(m[1]))
    return {"battle": {e: sorted(v) for e, v in battle.items()}, "field": dict(field), "jobs": dict(jobs)}


def load_bindings(path=DEFAULT_BINDINGS, census=None):
    """Cached bindings; rebuilt from the Character Workshop census when missing (slow: streams the census)."""
    path = Path(path)
    if path.is_file():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if "jobs" in raw:
            return {k: {int(e): v for e, v in raw[k].items()} for k in ("battle", "field", "jobs")}
    from ..correlation.characters import DEFAULT_CENSUS, read_census
    b = bindings(read_census(census or DEFAULT_CENSUS))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": "fforacle.recreation.party_bindings/1", **{k: {str(e): v for e, v in d.items()} for k, d in b.items()}}, indent=1), encoding="utf-8")
    return b


def party_sheets(sources, binds):
    """Distinct bound party sheets: key, kind, entry, slot, index map, palettes, members, member -> palette slot."""
    from ..mobile.images import entry_image, iter_entries
    out = {}
    for slot in sorted(sources.slots):
        pack = sources.pack(slot, "chpk.dat")
        if not pack:
            continue
        for entry, count, _ in iter_entries(pack):
            kind = "battle" if entry in binds["battle"] else "field" if entry in binds["field"] else None
            if kind is None:
                continue
            try:
                images = [entry_image(pack, entry, p, indexed=True) for p in range(count)]
            except Exception:
                continue
            if not images or any(i is None for i in images) or images[0].size != (BATTLE if kind == "battle" else FIELD):
                continue
            if kind == "field" and len(images) != 1:                # status-form sheets share member owners
                continue
            index = np.asarray(images[0])
            if any(not np.array_equal(np.asarray(i), index) for i in images[1:]):
                continue
            key = f"{kind}:{entry}:{hashlib.sha1(index.tobytes()).hexdigest()[:10]}"
            if key in out:
                out[key]["slots"].append(slot)
                continue
            members = binds["battle"][entry] if kind == "battle" else [binds["field"][entry]]
            members = [m for m in members if kind == "field" or m < len(images)]
            out[key] = {"key": key, "kind": kind, "entry": entry, "slot": slot, "slots": [slot], "index": index,
                        "palettes": [_palette(i) for i in images], "members": members,
                        "slot_of": {m: (m if kind == "battle" else 0) for m in members}}
    return sorted(out.values(), key=lambda s: (s["kind"] != "battle", s["entry"], s["key"]))


def used_indices(sheet):
    return sorted(set(np.unique(sheet["index"]).tolist()) - {0})


def member_colours(sheet, k):
    return np.array([sheet["palettes"][sheet["slot_of"][m]][k] for m in sheet["members"]])


def is_skin(rgb):
    r, g, b = (v / 255 for v in rgb)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return r >= g >= b and 0.02 <= h <= 0.12 and 0.12 <= s <= 0.62 and v >= 0.45


def is_outline(rgb):
    return max(rgb) <= 56


def head_share(sheet, k, cell=24, rows=9):
    """Share of index ``k``'s pixels in the top ``rows`` of each battle cell (hair sits there)."""
    ys = np.nonzero(sheet["index"] == k)[0]
    return float(np.mean(ys % cell < rows)) if len(ys) else 0.0


def suggest(sheets, tol=20, vote=0.5, head=0.75):
    """Pre-seeded roles: {sheet key: {index: (role, confidence)}}."""
    pools = defaultdict(list)                                  # member -> [(sheet key, varying colours)]
    varying = {}
    for s in sheets:
        if s["kind"] != "battle" or len(s["members"]) < 2:
            continue
        v = [k for k in used_indices(s) if np.ptp(member_colours(s, k), 0).max() > 0]
        varying[s["key"]] = v
        for m in s["members"]:
            pal = s["palettes"][s["slot_of"][m]]
            pools[m].append((s["key"], pal[v] if v else np.zeros((0, 3), np.int32)))
    hair = defaultdict(list)                                    # member -> (sheet, colour) of recurring hair, for field sheets
    out = {}
    for s in sheets:
        roles = {}
        for k in used_indices(s):
            cs = member_colours(s, k)
            if all(is_outline(c) for c in cs):
                roles[k] = ("outline", "HIGH")
            elif all(is_skin(c) for c in cs):
                roles[k] = ("skin", "MEDIUM")
            elif s["key"] in varying and k in varying[s["key"]]:
                votes = []
                for m, c in zip(s["members"], cs):
                    hits = [np.abs(p - c).max(1).min() <= tol for key, p in pools[m] if key != s["key"] and len(p)]
                    votes.append(np.mean(hits) if hits else 0.0)
                recurs = np.mean(votes) >= vote
                if recurs or head_share(s, k) >= head:
                    roles[k] = ("hair", "LOW")
                    if recurs:
                        for m, c in zip(s["members"], cs):
                            hair[m].append((s["key"], c))
                else:
                    roles[k] = ("accent", "MEDIUM")
            else:
                roles[k] = ("outfit", "HIGH" if s["kind"] == "battle" and len(s["members"]) > 1 else "LOW")
        out[s["key"]] = roles
    for s in sheets:                                            # field: hair if it matches the member's battle hair
        if s["kind"] != "field":
            continue
        m = s["members"][0]
        ref = hair.get(m, [])
        for k, (role, conf) in list(out[s["key"]].items()):
            c = member_colours(s, k)[0]
            if role == "outfit" and len({key for key, h in ref if np.abs(h - c).max() <= tol}) >= 2:
                out[s["key"]][k] = ("hair", "LOW")
    return out


def load_labels(path=DEFAULT_LABELS):
    """Reviewed roles: {sheet key: {index: role}} (empty when no label file exists)."""
    path = Path(path)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema") != SCHEMA:
        raise ValueError(f"{path}: not a {SCHEMA} file")
    return {key: {int(k): r for k, r in (v.get("roles") or {}).items() if r in ROLES} for key, v in raw.get("sheets", {}).items()}


def resolve(sheet, suggestions, labels):
    """Final role per index plus the indices still awaiting review (unlabelled, not HIGH)."""
    mine, sug = labels.get(sheet["key"], {}), suggestions.get(sheet["key"], {})
    roles, queue = {}, []
    for k in used_indices(sheet):
        if k in mine:
            roles[k] = mine[k]
        else:
            role, conf = sug.get(k, ("outfit", "LOW"))
            roles[k] = role
            if conf != "HIGH":
                queue.append(k)
    return roles, queue


def layer_images(sheet, member, roles, groups=GROUPS):
    """RGBA layer per group for one member (pixels whose index role belongs to the group)."""
    from PIL import Image
    index = sheet["index"]
    rgb = sheet["palettes"][sheet["slot_of"][member]][index].astype(np.uint8)
    out = {}
    for name, members in groups.items():
        ks = [k for k, r in roles.items() if r in members]
        alpha = np.isin(index, ks) & (index > 0)
        out[name] = Image.fromarray(np.dstack([rgb, alpha.astype(np.uint8) * 255]), "RGBA")
    return out
