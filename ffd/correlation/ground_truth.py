"""Known Android <-> Mobile correspondences from recipes and saved review verdicts.

Status ladder, strongest first: ``approved`` (enabled in the approved catalog),
``reviewed`` (a saved verdict of confirm), ``draft`` (catalog drafts and
disabled recipes), ``saved`` (portsets under ``baked/``), ``proposal``
(generated proposals under ``local/asset_review/claude_proposals``).
A ``revise`` or ``keep-android`` verdict is kept as a negative label.
"""
import json
from pathlib import Path

from ..ports.model import effective_options, load_portset, target_stem, effect_target_label

ROOT = Path(__file__).resolve().parents[2]
STATUS_RANK = {"approved": 0, "reviewed": 1, "draft": 2, "saved": 3, "proposal": 4}
DRAFT_FILES = ("data/tileset_review_candidates.json", "data/asset_review_candidates.json",
               "data/palette_shape_candidates.json")


def _portset_files(root):
    yield "approved", root / "data/approved_ports.json"
    for rel in DRAFT_FILES:
        yield "draft", root / rel
    for path in sorted((root / "baked").glob("*.json")) + sorted((root / "baked").glob("*/*.json")):
        yield "saved", path
    for path in sorted((root / "local/asset_review/claude_proposals").glob("*.json")):
        yield "proposal", path


def _is_portset(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("format") == "fforacle-ports"


def target_label(item):
    if item.kind == "effect":
        return "Effect " + effect_target_label(item)
    return target_stem(item) or f"new {item.kind}"


def verdicts(root=ROOT, folders=None):
    """Saved review decisions keyed by (asset, candidate); later files win."""
    out = {}
    folders = folders or [root / "local/asset_review/feedback"]
    for folder in folders:
        for path in sorted(Path(folder).glob("*.json"), key=lambda p: p.stat().st_mtime):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (not isinstance(data, dict) or data.get("format") != "fforacle-asset-review"
                    or not isinstance(data.get("assets"), list)):
                continue
            for row in data["assets"]:
                if isinstance(row, dict) and row.get("asset") and row.get("candidate"):
                    out[(row["asset"], row["candidate"])] = dict(row, file=path.name)
    return out


def collect(root=ROOT, feedback_folders=None):
    """Return one record per (target, recipe) with source, status and any verdicts."""
    root = Path(root)
    records, seen = [], set()
    for status, path in _portset_files(root):
        if not path.is_file() or not _is_portset(path):
            continue
        for item in load_portset(path).items:
            if status == "approved" and not item.enabled:
                status_i = "draft"
            else:
                status_i = status
            key = (item.id, str(path))
            if key in seen:
                continue
            seen.add(key)
            records.append({"target": target_label(item), "kind": item.kind, "recipe": item.id,
                            "file": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
                            "source": dict(item.source), "mode": item.target.get("mode", "replace"),
                            "status": status_i, "verdicts": []})
            stem = target_stem(item)
            if item.kind == "character" and stem and effective_options(item).get("menu_sheet", True):
                # Battle specs also write the menu companion fldchr{id}_{palette}_1 (character_battle_menu.json).
                records.append(dict(records[-1], target=stem + "_1", companion=True, verdicts=[]))
    by_recipe = {}
    for rec in records:
        by_recipe.setdefault(rec["recipe"], []).append(rec)
    for (asset, candidate), row in verdicts(root, feedback_folders).items():
        recipe = row.get("recipe") or (candidate if candidate.startswith("claude-") else None)
        for rec in by_recipe.get(recipe, ()):
            if rec["target"] == asset or asset.startswith(rec["target"]) or rec["target"].startswith("new"):
                rec["verdicts"].append({"decision": row.get("decision", ""), "candidate": candidate,
                                        "note": row.get("instructions", ""), "file": row["file"]})
                if row.get("decision") == "confirm" and STATUS_RANK[rec["status"]] > STATUS_RANK["reviewed"]:
                    rec["status"] = "reviewed"
    records.sort(key=lambda r: (r["target"], STATUS_RANK[r["status"]], r["recipe"]))
    return records


def best_by_target(records):
    """Strongest positive record per target (approved, then reviewed, ...), skipping rejected ones."""
    best = {}
    for rec in records:
        if any(v["decision"] in ("revise", "keep-android") for v in rec["verdicts"]) and rec["status"] != "approved":
            continue
        cur = best.get(rec["target"])
        if cur is None or STATUS_RANK[rec["status"]] < STATUS_RANK[cur["status"]]:
            best[rec["target"]] = rec
    return best
