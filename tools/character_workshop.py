"""Read-only Character Workshop census and separate human review records."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.character_workshop.inventory import collect
from ffd.character_workshop.core import review_candidate
from ffd.character_workshop.mask_review import write_review
from ffd.character_workshop.reconstruction import rank_composites, review_composite
from ffd.character_workshop.review_queue import DEFAULT_REVIEWS, read_decisions
from ffd.character_workshop.source_references import REVIEWS as REFERENCE_REVIEWS, ReferenceIndex


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    census = sub.add_parser("census")
    for name in ("mobile", "android", "custom"):
        census.add_argument("--"+name, action="append", default=[], type=Path)
    census.add_argument("--layouts", type=Path, help="Occurrence-ID keyed explicit frame rectangles and evidence")
    review = sub.add_parser("review")
    rank = sub.add_parser("rank", help="Rank composites from accepted mask decisions")
    rank.add_argument("--report", type=Path, required=True)
    rank.add_argument("--review", type=Path, action="append", default=[], help="Saved mask decision, repeatable")
    rank.add_argument("--review-dir", type=Path, help="Mask decision directory (default: local/mask_reviews)")
    rank.add_argument("--catalog", type=Path, default=ROOT / "data" / "approved_ports.json")
    rank.add_argument("--explore", action="store_true", help="Shortlist unreviewed shapes for pending analysis")
    rank.add_argument("--reassess", action="store_true", help="Include sheets with an existing match or catalog reference")
    rank.add_argument("--limit", type=int, default=5, help="Maximum proposals per target (1–25)")
    composite = sub.add_parser("review-composite", help="Record a human decision on a ranked composite")
    coverage = sub.add_parser("source-coverage", help="Measure the Creator's source-reference review coverage")
    coverage.add_argument("--report", type=Path, required=True, help="Workshop native census")
    coverage.add_argument("--review-dir", type=Path, default=REFERENCE_REVIEWS)
    for command in (review, composite):
        command.add_argument("--report", type=Path, required=True)
        command.add_argument("--candidate", required=True)
        command.add_argument("--decision", choices=("accept", "reject", "needs_changes"), required=True)
        command.add_argument("--reviewer", required=True)
        command.add_argument("--note", required=True)
    for command in (census, review, rank, composite, coverage):
        command.add_argument("--out", type=Path, required=True, help="New JSON file; overwrite refused")
    args = p.parse_args(argv)
    # Keep outputs outside sources and authoritative catalogs/code. Existing files
    # are refused even if the caller explicitly points at an original recipe.
    output = args.out.resolve()
    protected = [ROOT / n for n in ("ffd", "data", "baked", "tools", "tests", "docs")]
    inputs = ([*args.mobile, *args.android, *args.custom,
               *([args.layouts] if args.layouts else [])] if args.command == "census" else [args.report])
    if args.command == "rank":
        inputs.extend([args.catalog, *args.review])
        if args.review_dir and not args.review_dir.is_dir():
            p.error("Review directory does not exist")
        # An explicit list stays isolated unless the caller also passes a directory.
        review_dir = args.review_dir or (None if args.review else DEFAULT_REVIEWS)
        if review_dir:
            inputs.append(review_dir)
            if output.is_relative_to(review_dir.resolve()):
                p.error("Ranking output must be outside the mask decisions folder")
    if args.command == "source-coverage" and output.is_relative_to(args.review_dir.resolve()):
        p.error("Coverage output must be outside the source reference decisions folder")
    for value in [*protected, *inputs]:
        value = value.resolve()
        if output == value or (value.is_dir() and output.is_relative_to(value)):
            p.error("Output must be outside source inputs and authoritative FFOracle directories")
    if output.exists():
        p.error("Output already exists")
    if args.command == "census":
        if not (args.mobile or args.android or args.custom):
            p.error("Supply at least one explicit source path")
        layouts = json.loads(args.layouts.read_text(encoding="utf-8")) if args.layouts else None
        result = collect(args.mobile, args.android, args.custom, layouts)
    else:
        with args.report.open(encoding="utf-8") as stream:
            report = json.load(stream)
        if args.command == "source-coverage":
            result = ReferenceIndex(report, args.report, args.review_dir).coverage()
            summary = {k: result[k] for k in ("unclassified", "invalid_decisions", "review_file_errors")}
            summary["sources"] = len(result["sources"])
        elif args.command == "rank":
            reviews, errors = read_decisions(review_dir) if review_dir else ([], [])
            reviews.extend(json.loads(path.read_text(encoding="utf-8")) for path in args.review)
            result = rank_composites(report, reviews, catalog=args.catalog, explore=args.explore,
                                     reassess=args.reassess, limit=args.limit)
            result["review_file_errors"] = errors
            result["review_inputs"] = len(reviews)
            summary = {"targets": len(result["targets"]), "usable_android_donors": result["usable_android_donors"],
                       "composites": sum(len(row["candidates"]) for row in result["targets"]), **result["counts"]}
        else:
            handler = review_candidate if args.command == "review" else review_composite
            result = handler(report, args.candidate, args.decision, args.reviewer, args.note)
            summary = {"review_written": True}
        write_review(output, args.report, report, result)
        print(json.dumps(summary))
        return 0
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({**result["counts"], "layout_coverage": result["layout_coverage"],
                      "warnings": len(result["warnings"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
