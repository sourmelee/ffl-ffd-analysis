"""Measure how often each family's confidence tier picks the approved Mobile source."""
from collections import Counter, defaultdict


def same_source(candidate, source):
    return (candidate.get("pack") in (None, source.get("pack")) and candidate.get("entry") == source.get("entry")
            and candidate.get("palette") == source.get("palette", 0))


def calibrate(results, truth, tier_fn, *, family):
    """``truth``: target -> approved record. Returns per-tier counts and precision of the top pick."""
    table = defaultdict(Counter)
    for target, row in results.items():
        rec = truth.get(target)
        if rec is None or rec["kind"] != family or rec["status"] != "approved":
            continue
        tier, best = tier_fn(row)
        table[tier]["n"] += 1
        table[tier]["top_correct"] += bool(best and same_source(best, rec["source"]))
        table[tier]["entry_correct"] += bool(best and best.get("entry") == rec["source"].get("entry"))
    return {t: {**c, "precision": round(c["top_correct"] / c["n"], 3) if c["n"] else None,
                "entry_precision": round(c["entry_correct"] / c["n"], 3) if c["n"] else None} for t, c in table.items()}
