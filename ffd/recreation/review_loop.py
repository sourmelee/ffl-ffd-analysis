"""M5: turn saved review verdicts into accepted recipes, a fix queue and rejections.

Review pages (``tools/asset_review.py`` galleries, the recreation gallery) save
``fforacle-asset-review`` files; **Save to folder…** writes them into
``local/asset_review/feedback/``. Each record names the asset (target stem), the
candidate and, for recipe candidates, the recipe id. ``apply`` matches the
records against draft portsets and sorts them:

* ``confirm`` (gallery: Implement / Confirm) -> **accepted**: a copy of the
  recipe with the verdict appended. Protected replacements stay disabled.
* ``revise`` (Needs fix) -> **fixes**: a disabled copy carrying the reviewer's
  instructions and directions, for the next generator pass;
* ``keep-android`` -> **rejected** target, which the generators then skip.

Two confirmed recipes for one target, or a verdict whose recipe cannot be
found, are reported instead of guessed. Nothing touches the tracked catalog
unless ``promote`` is called. Replacements need separate, revision-bound
override reviews for all current owners of the output.
"""
from datetime import date
import json
from pathlib import Path

from ..correlation.ground_truth import target_label, verdicts
from ..character_workshop.core import identity
from ..ports.approved import _outputs
from ..ports.model import PortItem, PortSet, effective_options, load_portset, save_portset

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "fforacle.recreation.review_state/1"
STATE = ROOT / "local/recreation/review_state.json"
ACCEPTED = ROOT / "local/recreation/accepted.json"
FIXES = ROOT / "local/recreation/fix_queue.json"
CATALOG = ROOT / "data/approved_ports.json"
FEEDBACK = ROOT / "local/asset_review/feedback"


def draft_files(root=ROOT):
    """Default draft portsets: recreation generators and generated proposals."""
    root = Path(root)
    files = sorted((root / "local/recreation").glob("g[0-9]_*.json")) + sorted((root / "local/recreation").glob("g3_compositions.json"))
    files += sorted((root / "local/asset_review/claude_proposals").glob("*.json"))
    return [p for p in dict.fromkeys(files) if p.is_file()]


def load_drafts(paths):
    """{recipe id: (item, path)} over portsets; the first file wins on duplicate ids."""
    out = {}
    for path in paths:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("format") != "fforacle-ports":
            continue
        for item in load_portset(path).items:
            out.setdefault(item.id, (item, Path(path)))
    return out


def _note(item, verdict, kind):
    words = verdict.get("instructions") or ""
    directions = verdict.get("directions") or []
    extra = f" Directions: {json.dumps(directions, ensure_ascii=False)}" if directions else ""
    tag = f"[{kind} {date.today().isoformat()} · {verdict.get('file', 'feedback')}]"
    return " ".join(x for x in (item.note, tag, words) if x) + extra


def outputs(item):
    stems = _outputs(item) or {target_label(item)}
    if item.kind == "character" and effective_options(item)["menu_sheet"]:
        stems.add(target_label(item) + "_1")
    return {stem.casefold() for stem in stems}


def override_request(old, new):
    """Bind the reviewer to conversion inputs, excluding dated review notes."""
    def revision(item):
        return identity({k: v for k, v in item.to_json().items() if k not in ("enabled", "note")})
    return {"target": target_label(new), "existing": old.id, "existing_revision": revision(old),
            "candidate": new.id, "candidate_revision": revision(new)}


def apply(verdict_map, drafts, catalog=None):
    """Sort verdicts into accepted / fixes / rejected / conflicts / unmatched (no files written)."""
    approved = {}
    if catalog is not None:
        for item in catalog.items:
            if item.enabled:
                for stem in outputs(item):
                    approved.setdefault(stem, set()).add(item.id)
    accepted, fixes, rejected, unmatched = {}, [], {}, []
    confirmed = {}
    for (asset, candidate), v in sorted(verdict_map.items()):
        decision = v.get("decision") or ""
        if not decision:
            continue
        if decision == "keep-android":
            rejected[asset] = {"asset": asset, "candidate": candidate, "file": v.get("file"), "instructions": v.get("instructions", "")}
            continue
        found = drafts.get(v.get("recipe") or "")
        if found is None:
            if decision in ("confirm", "revise"):
                unmatched.append({"asset": asset, "candidate": candidate, "decision": decision, "recipe": v.get("recipe"),
                                  "file": v.get("file")})
            continue
        item, path = found
        if decision == "confirm":
            confirmed.setdefault(asset, []).append((item, path, v))
        elif decision == "revise":
            copy = PortItem.from_json(dict(item.to_json(), enabled=False, note=_note(item, v, "needs fix")))
            fixes.append({"item": copy, "draft": str(path), "asset": asset, "instructions": v.get("instructions", ""),
                          "directions": v.get("directions") or []})
    conflicts = []
    for asset, rows in confirmed.items():
        if len({item.id for item, _, _ in rows}) > 1:
            conflicts.append({"asset": asset, "recipes": sorted({item.id for item, _, _ in rows}),
                              "reason": "more than one recipe confirmed for this target"})
            continue
        item, path, v = rows[0]
        if asset in rejected:
            conflicts.append({"asset": asset, "recipes": [item.id], "reason": "confirmed and kept Android"})
            continue
        copy = PortItem.from_json(dict(item.to_json(), enabled=True, note=_note(item, v, "accepted")))
        owners = set().union(*(approved.get(stem, set()) for stem in outputs(item)))
        accepted[asset] = {"item": copy, "draft": str(path), "replaces": sorted(owners - {item.id})}
    return {"accepted": accepted, "fixes": fixes, "rejected": rejected, "conflicts": conflicts, "unmatched": unmatched}


def state_json(result):
    def rel(p):
        p = Path(p)
        return p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else str(p)
    return {"schema": SCHEMA, "date": date.today().isoformat(),
            "accepted": {a: {"recipe": r["item"].id, "draft": rel(r["draft"]), "replaces": r["replaces"]} for a, r in sorted(result["accepted"].items())},
            "fixes": [{"asset": f["asset"], "recipe": f["item"].id, "draft": rel(f["draft"]), "instructions": f["instructions"],
                       "directions": f["directions"]} for f in result["fixes"]],
            "rejected": dict(sorted(result["rejected"].items())), "conflicts": result["conflicts"], "unmatched": result["unmatched"]}


def write(result, state=STATE, accepted=ACCEPTED, fixes=FIXES):
    Path(state).parent.mkdir(parents=True, exist_ok=True)
    Path(state).write_text(json.dumps(state_json(result), indent=1, ensure_ascii=False), encoding="utf-8")
    copies = [PortItem.from_json(dict(r["item"].to_json(), enabled=not r["replaces"]))
              for _, r in sorted(result["accepted"].items())]
    save_portset(PortSet(copies, name="Accepted recreation recipes",
                         notes="Confirmed recipes. Protected replacements remain disabled."), accepted)
    save_portset(PortSet([f["item"] for f in result["fixes"]], name="Recreation fix queue",
                         notes="Disabled recipes marked Needs fix, with the reviewer's instructions in their notes."), fixes)


def raw_catalog(path):
    # Keep portable relative layout references when saving the tracked catalog.
    return PortSet.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


def promotion_plan(result, catalog):
    """Recompute all collisions against the live catalog, including same-ID changes."""
    proposed = {}
    requests = []
    seen = set()
    existing = {item.id: item for item in catalog.items}
    for asset, row in sorted(result["accepted"].items()):
        item = row["item"]
        keys = outputs(item)
        if not item.enabled or asset.casefold() not in keys:
            raise ValueError(f"Confirmation does not match recipe target: {asset}")
        if keys & seen or item.id in proposed:
            raise ValueError(f"Conflicting proposed outputs for {asset}")
        seen.update(keys)
        same = existing.get(item.id)
        if same:
            check = override_request(same, item)
            if check["existing_revision"] != check["candidate_revision"]:
                raise ValueError(f"Recipe ID already in use with different contents: {item.id}")
            if same.enabled:
                continue
        proposed[item.id] = item
        for old in catalog.items:
            if old.enabled and keys & outputs(old):
                requests.append(override_request(old, item))
    return proposed, requests


def promote(result, catalog_path=CATALOG, overrides=()):
    """Fail the entire batch before writing if a protected output lacks a review."""
    catalog = raw_catalog(catalog_path)
    proposed, requests = promotion_plan(result, catalog)
    for request in requests:
        if not any(isinstance(v, dict) and v.get("decision") == "replace"
                   and all(v.get(k) == value for k, value in request.items())
                   and all(isinstance(v.get(k), str) and v[k].strip() for k in ("reviewer", "reason"))
                   for v in overrides):
            raise ValueError(f"Separate override review required for {request['target']}")
    by_id = {item.id: item for item in catalog.items}
    added, disabled = [], []
    for request in requests:
        old = by_id[request["existing"]]
        if old.enabled:
            old.enabled = False
            old.note = f"{old.note} [superseded by {request['candidate']} {date.today().isoformat()}]".strip()
            disabled.append(old.id)
    for key, item in proposed.items():
        if key in by_id:
            by_id[key].enabled, by_id[key].note = True, item.note
        else:
            catalog.items.append(item)
        added.append(key)
    if added:
        save_portset(catalog, catalog_path)
    return added, disabled


def rejected_targets(state=STATE):
    """Targets reviewers kept as Android (generators skip them)."""
    path = Path(state)
    if not path.is_file():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")).get("rejected", {}))
    except ValueError:
        return set()


def run(feedback=FEEDBACK, drafts=None, catalog_path=CATALOG):
    return apply(verdicts(folders=[Path(feedback)]), load_drafts(drafts or draft_files()),
                 load_portset(catalog_path) if Path(catalog_path).is_file() else None)
