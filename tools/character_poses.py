"""Rank native party pose alignments and report local pixel coverage."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.character_workshop.mask_review import write_review
from ffd.character_workshop.party_poses import DEFAULT_REVIEWS, analyze, read_pose_reviews
from ffd.character_workshop.review_queue import DEFAULT_CATALOG


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--census", type=Path, required=True)
    parser.add_argument("--android", type=Path, help="Required when the census has multiple Android sources")
    parser.add_argument("--source", action="append", default=[], help="Limit to this Mobile source basename, repeatable")
    parser.add_argument("--reviews", type=Path, default=DEFAULT_REVIEWS)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--radius", type=int, default=4)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists() or args.out.resolve().is_relative_to(args.reviews.resolve()):
        parser.error("Choose a new report file outside the pose review folder")
    start = time.perf_counter()
    with args.census.open(encoding="utf-8") as file:
        census = json.load(file)
    events, errors = read_pose_reviews(args.reviews)
    report = analyze(census, catalog=args.catalog, android_path=args.android,
                     source_names=args.source, reviews=events, radius=args.radius, limit=args.limit)
    report.update(review_inputs=len(events), review_file_errors=errors)
    write_review(args.out, args.census, census, report, compact=True)
    print(json.dumps({**report["summary"], "scoped_mobile_occurrences": report["scoped_mobile_occurrences"],
                      "review_inputs": len(events), "seconds": round(time.perf_counter()-start, 2)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
