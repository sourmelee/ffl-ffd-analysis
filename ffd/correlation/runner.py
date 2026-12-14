"""Resumable, time-budgeted family runs: results append to local/correlation/cache/<family>.jsonl."""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "local/correlation/cache"


def cached(family):
    path = CACHE / f"{family}.jsonl"
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["target"]] = row
    return out


def run(family, targets, match, *, budget=150.0, restart=False, log=print):
    """Call ``match(target)`` for targets not yet cached until the time budget runs out."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{family}.jsonl"
    if restart and path.exists():
        path.write_text("", encoding="utf-8")
    done = cached(family)
    start = time.monotonic()
    pending = [t for t in targets if t not in done]
    with path.open("a", encoding="utf-8") as out:
        for n, target in enumerate(pending):
            if time.monotonic() - start > budget:
                break
            row = match(target)
            row["target"] = target
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            done[target] = row
    remaining = sum(t not in done for t in targets)
    log(f"{family}: {len(done)} of {len(targets)} targets done, {remaining} remaining")
    return done, remaining
