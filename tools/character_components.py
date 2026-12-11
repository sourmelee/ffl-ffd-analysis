"""Build and query the local Character Workshop semantic component library."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.character_workshop.component_library import ComponentLibrary, build_library
from ffd.character_workshop.custom_composition import render_custom
from ffd.character_workshop.mask_review import write_review
from ffd.character_workshop.semantic import analyze
from ffd.character_workshop.source_audit import excluded_layouts, inventory_sources


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    extract = subcommands.add_parser("extract", help="Build a new library from native frame contrasts")
    extract.add_argument("--census", type=Path, required=True)
    extract.add_argument("--source", action="append", default=[], help="Optional source basename, repeatable")
    extract.add_argument("--job", action="append", type=int, help="Optional job ID, repeatable")
    extract.add_argument("--out", type=Path, required=True)
    search = subcommands.add_parser("search")
    search.add_argument("--library", type=Path, required=True)
    search.add_argument("--reviews", type=Path, default=ROOT / "local" / "component_reviews")
    search.add_argument("--query", default="")
    search.add_argument("--role")
    search.add_argument("--status")
    search.add_argument("--limit", type=int, default=20)
    audit = subcommands.add_parser("audit", help="Inventory source containers and explain excluded rectangles")
    audit.add_argument("--android-root", type=Path, default=ROOT.parent / "Android")
    audit.add_argument("--mobile-root", type=Path, default=ROOT.parent / "Mobile")
    audit.add_argument("--census", type=Path, required=True)
    audit.add_argument("--out", type=Path, required=True)
    render = subcommands.add_parser("render-custom", help="Render an original custom PNG composition")
    render.add_argument("--recipe", type=Path, required=True)
    render.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "extract":
        started = time.perf_counter()
        with args.census.open(encoding="utf-8") as file:
            census = json.load(file)
        proposals, stats, warnings = analyze(census, source_names=args.source, job_limit=args.job)
        library = build_library(proposals, stats, warnings)
        write_review(args.out, args.census, census, library, compact=True)
        print(json.dumps({"components": library["counts"], "sources": stats, "warnings": warnings,
                          "seconds": round(time.perf_counter()-started, 2)}, indent=2))
    elif args.command == "audit":
        started = time.perf_counter()
        with args.census.open(encoding="utf-8") as file:
            census = json.load(file)
        result = {"schema": "fforacle.character_workshop.source_audit/1",
                  "sources": inventory_sources(args.android_root, args.mobile_root),
                  "excluded_layouts": excluded_layouts(census)}
        write_review(args.out, args.census, {"sources": [
            {"path": args.android_root}, {"path": args.mobile_root}]}, result)
        print(json.dumps({"source_rows": len(result["sources"]), "excluded_layouts": result["excluded_layouts"],
                          "seconds": round(time.perf_counter()-started, 2)}, indent=2))
    elif args.command == "render-custom":
        # Custom exports stay below FFOracle's disposable local output folder.
        output = args.out.resolve()
        local = (ROOT / "local").resolve()
        if not output.is_relative_to(local) or output.suffix.casefold() != ".png":
            parser.error("Choose a new PNG output under FFOracle local/")
        if output.exists():
            parser.error("Output already exists")
        with args.recipe.open(encoding="utf-8") as file:
            recipe = json.load(file)
        image = render_custom(recipe, args.recipe.resolve().parent)
        with output.open("xb") as file:
            image.save(file, format="PNG")
        print(f"Rendered custom composition: {image.width} × {image.height}")
    else:
        with args.library.open(encoding="utf-8") as file:
            report = json.load(file)
        library = ComponentLibrary(report, args.library, args.reviews)
        matches = list(library.search(args.query, role=args.role, status=args.status))
        print(json.dumps({"matches": len(matches), "skipped_reviews": library.ignored,
                          "components": [{"id": row["id"], "name": label, "status": state}
                                         for row, label, state in matches[:args.limit]]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
