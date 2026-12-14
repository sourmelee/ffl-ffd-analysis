#!/usr/bin/env python3
"""Android <-> Mobile correlation tools (recreation kit, docs/development/recreation_kit.md).

Subcommands::

    python tools/correlation.py ground-truth
    python tools/correlation.py run --family monster --budget 150      # repeat until 0 remaining
    python tools/correlation.py atlas

``run`` matches one family (monster, tileset, picture, character) for at most
``--budget`` seconds and appends to ``local/correlation/cache/``; rerun to
continue, ``--restart`` to start over. ``atlas`` merges the caches, calibrates
every tier against approved recipes and writes ``local/correlation/atlas.json``
plus ``atlas.md``.

``ground-truth`` indexes every recipe (approved catalog, drafts, baked portsets,
generated proposals) and the saved review verdicts in
``local/asset_review/feedback/`` into one table of known correspondences.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.correlation import ground_truth


def cmd_ground_truth(args):
    records = ground_truth.collect(ROOT, args.feedback or None)
    best = ground_truth.best_by_target(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"schema": "fforacle.correlation.ground_truth/1", "records": records}, indent=1), encoding="utf-8")
    print(f"{len(records)} recipe records for {len({r['target'] for r in records})} targets")
    print("records by status:", dict(Counter(r["status"] for r in records)))
    print("strongest per target:", dict(Counter((r["kind"], r["status"]) for r in best.values()).most_common(14)))
    print("verdicts:", dict(Counter(v["decision"] or "note" for r in records for v in r["verdicts"])))
    print(args.out)


def cmd_run(args):
    from ffd.correlation import inputs, runner
    base, sources, _ = inputs.load()
    if args.family == "monster":
        from ffd.correlation.monsters import Monsters
        family = Monsters(base, sources)
        links = family.reskins()
        match = lambda stem: family.match(stem, links)
    elif args.family == "tileset":
        from ffd.correlation.tilesets import Tilesets
        family = Tilesets(base, sources)
        match = family.match
    elif args.family == "picture":
        from ffd.correlation.pictures import Pictures
        family = Pictures(base, sources)
        match = family.match
    else:
        from ffd.correlation.characters import Characters
        family = Characters(base, sources, args.census) if args.census else Characters(base, sources)
        match = family.match
    _, remaining = runner.run(args.family, family.targets, match, budget=args.budget, restart=args.restart)
    sys.exit(0 if remaining == 0 else 3)


def cmd_atlas(args):
    from ffd.correlation import atlas
    data = atlas.build(ROOT)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    md = args.out.with_suffix(".md")
    md.write_text(atlas.report(data), encoding="utf-8")
    for name, fam in data["families"].items():
        print(f"{name}: {len(fam['targets'])} targets, {len(fam['opportunities'])} opportunities")
    print(args.out)
    print(md)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    gt = sub.add_parser("ground-truth", help="index known correspondences")
    gt.add_argument("--out", type=Path, default=ROOT / "local/correlation/ground_truth.json")
    gt.add_argument("--feedback", type=Path, action="append", help="extra folder of saved review feedback")
    gt.set_defaults(func=cmd_ground_truth)
    run = sub.add_parser("run", help="match one family within a time budget (resumable)")
    run.add_argument("--family", choices=("monster", "tileset", "picture", "character"), required=True)
    run.add_argument("--budget", type=float, default=150.0, help="seconds before stopping (rerun to continue)")
    run.add_argument("--restart", action="store_true", help="discard cached results for this family")
    run.add_argument("--census", type=Path, help="Character Workshop native census (character family)")
    run.set_defaults(func=cmd_run)
    at = sub.add_parser("atlas", help="merge family results, calibrate and report")
    at.add_argument("--out", type=Path, default=ROOT / "local/correlation/atlas.json")
    at.set_defaults(func=cmd_atlas)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
