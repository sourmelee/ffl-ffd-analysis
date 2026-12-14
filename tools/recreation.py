#!/usr/bin/env python3
"""Recreation-kit generators and their review gallery (docs/development/recreation_kit.md).

Subcommands::

    python tools/recreation.py derive --family monster
    python tools/recreation.py gallery --portset local/recreation/g4_monster.json

``derive`` (generator G4) writes a disabled draft for every atlas target that has
no strong Mobile source and no approved recipe: Mobile-look art derived from the
Android original (2:1 block reduction, hard alpha, closest Mobile palette or
k-means colours, re-expanded 2x). Run ``tools/correlation.py atlas`` first.
``gallery`` renders draft portsets through the Ports converter into
``baked/Recreation review/Review recreation.html`` (Implement / Needs fix /
Keep Android; folder auto-save like the other review pages).
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.correlation import inputs
from ffd.recreation import generate

KIND = {"monster": ("monster", re.compile(r"mon(\d+)_(\d+)$")), "character": ("character", re.compile(r"fldchr(\d+)_(\d+)$")),
        "tileset": ("tileset", re.compile(r"mc(\d+)_(\d+)$")), "picture": ("picture", None)}


def cmd_derive(args):
    base, sources, _ = inputs.load()
    kind, pattern = KIND[args.family]
    ramps = generate.ramp_library(sources, ("ene.dat",) if args.family == "monster" else ("ene.dat", "chpk.dat", "bip.dat#2", "img_etc.dat"))
    items, stats = [], Counter()
    for stem in generate.missing(args.family, args.atlas):
        android = base.original_image(stem)
        if android is None or android.getbbox() is None:
            stats["empty"] += 1
            continue
        if pattern:
            m = pattern.match(stem)
            if not m:
                stats["unsupported stem"] += 1
                continue
            target = {"id": int(m[1]), "variant": int(m[2]), "mode": "replace"}
        else:
            target = {"mode": "replace", "stem": stem}
        ramp, error = generate.choose_ramp(android, ramps, args.threshold)
        items.append(generate.derived_item(stem, kind, target, ramp, error, args.colours))
        stats["mobile ramp" if ramp else "k-means"] += 1
    out = args.out or ROOT / f"local/recreation/g4_{args.family}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"format": "fforacle-ports", "version": 1, "items": items}, indent=1), encoding="utf-8")
    print(f"{len(items)} drafts {dict(stats)} from {len(ramps)} Mobile palettes")
    print(out)


def _item_key(item):
    import hashlib
    blob = json.dumps({"id": item.id, "kind": item.kind, "source": item.source, "target": item.target, "options": item.options}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def cmd_gallery(args):
    """Render drafts (cached per recipe content, time-budgeted) and write the page from the cache."""
    import time
    from PIL import Image
    from ffd.ports.approved import bind_source
    from ffd.ports.model import load_portset
    sys.path.insert(0, str(ROOT / "tools"))
    import asset_review as AR
    base, sources, paths = inputs.load()
    ctx = {"sp_paths": paths, "tileset_builds": json.loads((ROOT / "data/custom_palettes.json").read_text(encoding="utf-8"))}
    gallery = AR.Gallery(args.out.parent / "review-images")
    cache_path = args.out.parent / "render-cache.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() and not args.restart else {}
    start, pending = time.monotonic(), 0
    for path in args.portset:
        for item in load_portset(path).items:
            key = _item_key(item)
            if key not in cache:
                if time.monotonic() - start > args.budget:
                    pending += 1
                    continue
                try:
                    bound = bind_source(item, sources, ctx)
                    outs = []
                    for stem, image, donor, original, notes, anchors in AR.render_options(bound, sources, base, ctx):
                        orig = original if original is not None else base.original_image(stem)
                        outs.append({"stem": stem, "image": gallery.picture(image), "original": gallery.picture(orig),
                                     "donor": gallery.picture(donor) if donor is not None else None,
                                     "notes": [str(n) for n in notes]})
                    cache[key] = {"outs": outs}
                except Exception as exc:          # keep the card, show the problem
                    cache[key] = {"error": f"{type(exc).__name__}: {exc}"}
            entry = cache[key]
            for out in entry.get("outs", ()):
                row = gallery.row(out["stem"], f"{AR.group_for(out['stem'], item.kind)} · {path.stem}")
                row["original"] = row["original"] or out["original"]
                gallery.add(row, option_id=item.id, status="Draft", label="Proposal: " + path.stem, origin=path.name,
                            source=json.dumps(item.source, ensure_ascii=False)[:160], recipe=item.id, note=item.note,
                            image=out["image"], donor=out["donor"], render_notes=out["notes"])
            if "error" in entry:
                row = gallery.row(generate_target(item), f"Render errors · {path.stem}")
                gallery.add(row, option_id=item.id, status="Draft", label="Render error", origin=path.name,
                            recipe=item.id, note=entry["error"], image=None)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    data = json.dumps({"assets": gallery.ordered()}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = (AR.TEMPLATE / "page.html").read_text(encoding="utf-8")
    html = html.replace("/* REVIEW_CSS */", (AR.TEMPLATE / "page.css").read_text(encoding="utf-8"))
    js = (AR.TEMPLATE / "page.js").read_text(encoding="utf-8").replace('"fforacle-unified-review-v2"', f'"{args.storage_key}"')
    html = html.replace("/* REVIEW_SCRIPT */", js).replace("/* REVIEW_DATA */", data)
    html = (html.replace("<title>FFOracle · Unified graphics review</title>", "<title>FFOracle · Recreation review</title>")
                .replace("<h1>Unified graphics review</h1>", "<h1>Recreation review</h1>")
                .replace('title="Confirm (C)">Confirm<', 'title="Implement (C)">Implement<')
                .replace('title="Request changes (R)">Request changes<', 'title="Needs fix (R)">Needs fix<'))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    AR.atomic_text(args.out, html)
    errors = sum("error" in v for v in cache.values())
    print(f"{len(gallery.rows)} cards, {errors} render errors, {pending} drafts still to render (rerun to continue)")
    print(args.out)
    sys.exit(0 if not pending else 3)


def generate_target(item):
    s = item.source
    return s.get("stem") or item.id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("derive", help="G4: drafts derived from Android art for targets without Mobile sources")
    d.add_argument("--family", choices=tuple(KIND), required=True)
    d.add_argument("--atlas", type=Path, default=generate.ATLAS)
    d.add_argument("--threshold", type=float, default=16.0, help="max palette fit error to use a Mobile palette")
    d.add_argument("--colours", type=int, default=16)
    d.add_argument("--out", type=Path)
    d.set_defaults(func=cmd_derive)
    g = sub.add_parser("gallery", help="render draft portsets into a review page")
    g.add_argument("--portset", type=Path, action="append", required=True)
    g.add_argument("--out", type=Path, default=ROOT / "baked/Recreation review/Review recreation.html")
    g.add_argument("--storage-key", default="fforacle-recreation-review")
    g.add_argument("--budget", type=float, default=140.0, help="seconds of rendering before writing the page")
    g.add_argument("--restart", action="store_true", help="discard the render cache")
    g.set_defaults(func=cmd_gallery)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
