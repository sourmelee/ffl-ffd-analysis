"""Merge family results into one atlas with calibration and coverage."""
from collections import Counter
from datetime import date

from . import calibrate, characters, ground_truth, monsters, pictures, runner, tilesets

FAMILIES = {"monster": monsters, "tileset": tilesets, "picture": pictures, "character": characters}
SCHEMA = "fforacle.correlation.atlas/1"
STRONG = {"monster": {"high", "remap"}, "tileset": {"exact", "same id", "covered"},
          "picture": {"exact", "redrawn"}, "character": {"high", "remap"}}


def build(root=ground_truth.ROOT):
    records = ground_truth.collect(root)
    truth = ground_truth.best_by_target(records)
    atlas = {"schema": SCHEMA, "date": date.today().isoformat(), "families": {}}
    for name, module in FAMILIES.items():
        results = runner.cached(name)
        if not results:
            continue
        targets = {}
        for target, row in sorted(results.items()):
            tier, best = module.tier(row)
            rec = truth.get(target)
            targets[target] = {"tier": tier, "best": best, "candidates": row.get("candidates", []),
                               "known": {"status": rec["status"], "recipe": rec["recipe"], "source": rec["source"]} if rec else None,
                               **{k: v for k, v in row.items() if k not in ("candidates", "target", "family")}}
        cal = calibrate.calibrate(results, truth, module.tier, family=name)
        coverage = Counter((t["tier"], t["known"]["status"] if t["known"] else "none") for t in targets.values())
        opportunities = sorted(k for k, t in targets.items()
                               if t["tier"] in STRONG[name] and (not t["known"] or t["known"]["status"] not in ("approved", "reviewed")))
        atlas["families"][name] = {"targets": targets, "calibration": cal,
                                   "coverage": {f"{a} / {b}": n for (a, b), n in sorted(coverage.items())},
                                   "opportunities": opportunities}
    return atlas


def report(atlas):
    lines = [f"# Correlation atlas · {atlas['date']}", "",
             "Tiers are measured against approved recipes (precision = top pick equals the approved source; "
             "entry = right Mobile entry). Opportunities are strong tiers without an approved or reviewed recipe.", ""]
    for name, fam in atlas["families"].items():
        lines += [f"## {name}", "", "| tier | approved pairs | top pick correct | entry correct |", "|---|---:|---:|---:|"]
        for tier_name, c in sorted(fam["calibration"].items()):
            lines.append(f"| {tier_name} | {c['n']} | {c['precision']:.0%} | {c['entry_precision']:.0%} |")
        lines += ["", "| tier / known recipe | targets |", "|---|---:|"]
        lines += [f"| {k} | {v} |" for k, v in fam["coverage"].items()]
        lines += ["", f"Opportunities: {len(fam['opportunities'])}", ""]
    return "\n".join(lines) + "\n"
