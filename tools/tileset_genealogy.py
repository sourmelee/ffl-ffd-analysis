"""Read-only, headless Cross-Chapter Tileset Family / Genealogy Analyzer.

Native inventory, exact and palette-independent Mobile comparisons, existing
Android evidence, conservative map-context candidates, and optional contact
sheets, plus deterministic fuzzy review candidates.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.inventory import collect
from ffd.tileset_genealogy.leave_one_out import build_leave_one_out_report
from ffd.tileset_genealogy.map_context import build_map_context_report
from ffd.tileset_genealogy.map_context_reporting import write_map_reviews
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.fuzzy_reporting import write_fuzzy_reviews
from ffd.tileset_genealogy.context_assessment import build_context_assessment
from ffd.tileset_genealogy.context_reporting import write_context_reviews
from ffd.tileset_genealogy.inventory import source_metadata
from ffd.tileset_genealogy.reporting import (
    contact_sheets, json_text, markdown_summary, write_reports,
)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for command in ("inventory", "analyze", "leave-one-out", "map-context", "fuzzy", "assess-context"):
        a = sub.add_parser(command, help={"inventory": "Inventory native cells",
            "analyze": "Infer exact-content candidate families",
            "leave-one-out": "Exclude each target chapter from donor discovery",
            "map-context": "Review conservative map/cell correspondence evidence",
            "fuzzy": "Review indexed Mobile-first redraw candidates",
            "assess-context": "Assess saved fuzzy proposals against independent map reviews"}[command])
        a.add_argument("--sp-dir", type=Path, help="Folder containing any available *.sp chapters")
        a.add_argument("--sp", action="append", default=[], metavar="[SLOT=]PATH",
                       help="Explicit scratchpad; optional user-confirmed slot, repeatable")
        a.add_argument("--obb", type=Path, help="Retail OBB or flat decoded Android folder")
        a.add_argument("--data-dir", type=Path, default=ROOT / "data", help="Read-only mapping evidence")
        a.add_argument("--out", required=True, type=Path, help="New genealogy JSON (existing files refused)")
        a.add_argument("--summary", type=Path, help="New Markdown report; defaults beside JSON")
        a.add_argument("--cache-dir", type=Path, help="Optional disposable content fingerprint cache")
        if command == "assess-context":
            a.add_argument("--fuzzy-report", type=Path, required=True, help="Source-bound saved fuzzy review JSON")
            a.add_argument("--map-pairs", type=Path, help="Optional hash-bound independent map confirmations")
            a.add_argument("--no-layout-review", action="store_true", help="Omit unconfirmed layout proposals and observations")
            a.add_argument("--review-dir", type=Path, help="Optional new map-crop review directory")
            a.add_argument("--review-limit", type=int, default=8)
            a.set_defaults(min_shared=4, min_coverage=.5, exact_only=False)
        elif command == "leave-one-out":
            a.add_argument("--chapter", action="append", help="Target source filename identity; repeatable, default all")
            a.add_argument("--mobile-only", action="store_true", help="Disable Android-derived projection candidates")
            a.set_defaults(min_shared=4, min_coverage=0.5, review_dir=None, review_limit=0, exact_only=False)
        elif command == "fuzzy":
            a.add_argument("--min-score", type=float, default=.94)
            a.add_argument("--max-candidates", type=int, default=8, help="Maximum retained artwork groups per query/platform")
            a.add_argument("--signature-radius", type=int, default=7, help="Approximate 64-bit signature radius, 0..7")
            a.add_argument("--max-bucket", type=int, default=256, help="Skip broader index postings, recording the overflow")
            a.add_argument("--mobile-only", action="store_true", help="Disable Android projection and candidates")
            a.add_argument("--review-dir", type=Path, help="Optional new native-cell review directory")
            a.add_argument("--review-limit", type=int, default=8)
            a.set_defaults(min_shared=4, min_coverage=.5, exact_only=False)
        elif command == "map-context":
            a.add_argument("--map-pairs", type=Path, help="Optional explicit map confirmations with evidence and layer pairs")
            a.add_argument("--anchor-tiles", type=int, default=4)
            a.add_argument("--anchor-positions", type=int, default=16)
            a.add_argument("--anchor-coverage", type=float, default=0.75)
            a.add_argument("--review-dir", type=Path, help="Optional new contact-sheet and proposal directory")
            a.add_argument("--review-limit", type=int, default=8)
            a.set_defaults(min_shared=4, min_coverage=0.5, exact_only=False)
        else:
            a.add_argument("--min-shared", type=int, default=4, help="Minimum distinct informative exact hashes")
            a.add_argument("--min-coverage", type=float, default=0.5, help="Partial-overlap review threshold")
            a.add_argument("--review-dir", type=Path, help="Optional new directory for contact sheets")
            a.add_argument("--review-limit", type=int, default=8, help="Maximum images per review kind")
            a.add_argument("--exact-only", action="store_true", help="Omit palette-independent analysis")
    for command in ("family", "tile", "report"):
        a = sub.add_parser(command, help="Inspect an existing genealogy JSON")
        a.add_argument("--input", type=Path, required=True)
        if command != "report":
            a.add_argument("--id", required=True, help="Exact family id or tile/<SHA-256>")
    return p


def _new_output(path, inputs, *, directory=False):
    resolved = path.resolve()
    if resolved.exists():
        raise ValueError(f"Refusing to overwrite existing output: {path}; choose a new path")
    protected = [ROOT / n for n in ("data", "ffd", "tests", "tools", "docs", ".git")]
    if any(resolved == p.resolve() or p.resolve() in resolved.parents for p in protected):
        raise ValueError(f"Output must be outside source/evidence directories: {path}")
    for source in inputs:
        source = source.resolve()
        if resolved == source or (source.is_dir() and source in resolved.parents):
            raise ValueError(f"Output would mutate an input collection: {path}")
        if directory and resolved in source.parents:
            raise ValueError(f"Output directory contains an input: {path}")
    return resolved


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        if args.command in ("family", "tile", "report"):
            report = json.loads(args.input.read_text(encoding="utf-8"))
            if args.command == "report":
                print(markdown_summary(report), end="")
                return 0
            key = "canonical_families" if args.command == "family" else "canonical_tiles"
            found = [r for r in report[key] if r["id"] == args.id]
            if not found:
                raise ValueError(f"Unknown {args.command} id: {args.id}")
            result = {args.command: found[0]}
            if args.command == "tile":
                ids = set(found[0]["occurrences"])
                result["occurrences"] = [t for t in report["tile_occurrences"] if t["id"] in ids]
            print(json_text(result), end="")
            return 0
        paths = []
        if args.sp_dir:
            if not args.sp_dir.is_dir():
                raise ValueError(f"Scratchpad directory does not exist: {args.sp_dir}")
            paths.extend((None, path) for path in sorted(args.sp_dir.glob("*.sp")))
        for spec in args.sp:
            if "=" in spec:
                slot, path = spec.split("=", 1)
                if not slot:
                    raise ValueError("An explicit slot must have a nonempty label")
            else:
                slot, path = None, spec
            paths.append((slot, Path(path)))
        if not paths and args.obb is None:
            raise ValueError("Supply at least one scratchpad or Android collection")
        if args.min_shared < 1 or not 0 <= args.min_coverage <= 1 or args.review_limit < 0:
            raise ValueError("Invalid matching/review thresholds")
        inputs = [Path(path) for _, path in paths] + [args.data_dir]
        if args.sp_dir:
            inputs.append(args.sp_dir)
        if args.obb:
            inputs.append(args.obb)
        if args.command in ("map-context","assess-context") and args.map_pairs:
            inputs.append(args.map_pairs)
        if args.command == "assess-context":
            inputs.append(args.fuzzy_report)
        out = _new_output(args.out, inputs)
        summary = _new_output(args.summary or out.with_suffix(".md"), inputs)
        if out == summary or out in summary.parents or summary in out.parents:
            raise ValueError("JSON and Markdown outputs must be distinct files")
        if args.review_dir:
            review = _new_output(args.review_dir, inputs, directory=True)
            if (review in out.parents or review in summary.parents or review == out
                    or review == summary or out in review.parents or summary in review.parents):
                raise ValueError("Review directory must be separate from report files")
        if args.cache_dir:
            # Cache may already exist, but must stay outside source collections.
            cache = args.cache_dir.resolve()
            protected = [ROOT / n for n in ("data", "ffd", "tests", "tools", "docs", ".git")]
            if any(cache == x.resolve() or x.resolve() in cache.parents for x in inputs + protected):
                raise ValueError("Fingerprint cache must be outside source/evidence collections")
            if cache == out or cache == summary or out in cache.parents or summary in cache.parents:
                raise ValueError("Cache and report files overlap")
            if args.review_dir and (cache == review or cache in review.parents or review in cache.parents):
                raise ValueError("Cache and review directories must be separate")
        leave_one_out = args.command == "leave-one-out"
        map_context = args.command == "map-context"
        fuzzy = args.command == "fuzzy"
        assess_context = args.command == "assess-context"
        android = None if (leave_one_out or fuzzy) and args.mobile_only else args.obb
        corpus = collect(paths, android, args.data_dir, args.cache_dir,
                         keep_images=bool(args.review_dir) or bool(leave_one_out and android) or map_context or fuzzy or assess_context,
                         map_context=map_context or assess_context)
        if not corpus.sheets:
            raise ValueError("No readable tileset sheets; " + json_text(corpus.warnings))
        if assess_context:
            saved = json.loads(args.fuzzy_report.read_text(encoding="utf-8"))
            corpus.sources.append({**source_metadata(args.fuzzy_report),"role":"saved_fuzzy_report"})
            manifest = None
            if args.map_pairs:
                manifest = json.loads(args.map_pairs.read_text(encoding="utf-8"))
                corpus.sources.append({**source_metadata(args.map_pairs),"role":"independent_map_confirmation"})
            report = build_context_assessment(corpus,saved,manifest,include_unconfirmed=not args.no_layout_review)
        elif fuzzy:
            report = build_fuzzy_report(corpus, cache_dir=args.cache_dir, min_score=args.min_score,
                max_candidates=args.max_candidates, signature_radius=args.signature_radius,
                max_bucket=args.max_bucket, include_android=not args.mobile_only)
        elif map_context:
            manifest = None
            if args.map_pairs:
                manifest = json.loads(args.map_pairs.read_text(encoding="utf-8"))
                if not isinstance(manifest, dict):
                    raise ValueError("Map pair manifest must be a JSON object")
                corpus.sources.append({**source_metadata(args.map_pairs), "role": "map_pair_manifest"})
            report = build_map_context_report(corpus, manifest, min_anchor_tiles=args.anchor_tiles,
                min_anchor_positions=args.anchor_positions, min_anchor_coverage=args.anchor_coverage)
        elif leave_one_out:
            report = build_leave_one_out_report(corpus, args.chapter, include_android=not args.mobile_only)
        else:
            report = build_report(corpus, inventory_only=args.command == "inventory",
                                  min_shared=args.min_shared, min_coverage=args.min_coverage,
                                  palette_independent=not args.exact_only)
        write_reports(report, out, summary)
        if args.review_dir:
            artifacts = (write_context_reviews(report,corpus,review,args.review_limit) if assess_context else
                         write_fuzzy_reviews(report, corpus, review, args.review_limit) if fuzzy else
                         write_map_reviews(report, corpus, review, args.review_limit) if map_context else
                         contact_sheets(report, corpus, review, args.review_limit))
            print(f"Review sheets: {len(artifacts)}")
        print(json_text(report["summary"]), end="")
        print(f"JSON: {out}\nSummary: {summary}")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    # Machine-readable queries and Markdown use UTF-8 on Windows as on disk.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
