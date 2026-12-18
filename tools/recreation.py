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

    python tools/recreation.py layers-page
    python tools/recreation.py layers-export

M3 layer decomposition. ``layers-page`` writes ``baked/Recreation review/Layer
labels.html``: every bound party sheet (31 battle job sheets, field sheets) with
suggested index roles to confirm or change; save its ``layer_labels.json`` into
``local/recreation/``. ``layers-export`` cuts every sheet and member into body /
identity / outfit / prop layers under ``local/recreation/layers/`` with a
``layer_library.json`` manifest that records which indices are still unreviewed.

    python tools/recreation.py ramp Ember outfit "#200808" "#7a1e10" "#d0502a" "#f8b070"
    python tools/recreation.py compose --from local/my-sol.retail.json --target-id 30 --variant 0

M4 / G3. ``ramp`` adds or replaces a named custom ramp (dark to light) for a
layer group or role in ``local/recreation/ramps.json``; rebuild the retail
wardrobe to offer it as a variant. ``compose`` turns a Creator retail export's
sidecar (or a composition JSON) into a disabled Ports character recipe in
``local/recreation/g3_compositions.json``: the approved recipe for that drawing
with ``source.compose`` added, for the ``gallery`` review like any draft.

    python tools/recreation.py remaster --view
    python tools/recreation.py review
    python tools/recreation.py review --promote

M5. ``review`` reads the saved verdicts in ``local/asset_review/feedback/``
(use **Save to folder…** on any review page), matches them to the draft
portsets (G3/G4 drafts, generated proposals, ``--portset``) and writes
``local/recreation/accepted.json`` (confirmed, protected replacements disabled),
``fix_queue.json`` (Needs fix, with instructions) and ``review_state.json``
(also the targets kept as Android, which ``derive`` then skips, plus conflicts
and unmatched verdicts). Compositions are frozen to palette-index overrides.
``--promote`` protects existing conversions unless a separate override review matches.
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


def _layer_inputs():
    from ffd.recreation import layers
    _, sources, _ = inputs.load()
    sheets = layers.party_sheets(sources, layers.load_bindings())
    return layers, sheets, layers.suggest(sheets)


def _member_names():
    try:
        from ffd.constants import CHARA_TABLE
        return {int(row[0]): str(row[2]) for row in CHARA_TABLE}
    except Exception:
        return {}


def cmd_layers_page(args):
    import base64
    layers, sheets, suggestions = _layer_inputs()
    names = _member_names()
    initial = None
    if layers.DEFAULT_LABELS.is_file():
        initial = json.loads(layers.DEFAULT_LABELS.read_text(encoding="utf-8"))
    data = {"schema": layers.SCHEMA, "storageKey": args.storage_key, "roles": list(layers.ROLES),
            "groups": {k: list(v) for k, v in layers.GROUPS.items()}, "initial": initial, "sheets": []}
    for s in sheets:
        used = layers.used_indices(s)
        counts = Counter(s["index"][s["index"] > 0].tolist())
        data["sheets"].append({
            "key": s["key"], "kind": s["kind"], "label": f'{s["kind"]} {s["entry"]}' + (f' · {names.get(s["members"][0], s["members"][0])}' if s["kind"] == "field" else ""),
            "w": int(s["index"].shape[1]), "h": int(s["index"].shape[0]), "slots": s["slots"],
            "index": base64.b64encode(s["index"].astype("uint8").tobytes()).decode("ascii"),
            "members": s["members"], "member_names": [names.get(m, str(m)) for m in s["members"]],
            "palettes": {m: {k: [int(v) for v in s["palettes"][s["slot_of"][m]][k]] for k in used} for m in s["members"]},
            "suggest": {k: list(suggestions[s["key"]][k]) for k in used}, "counts": {k: counts[k] for k in used}})
    template = (ROOT / "tools/layer_labels/page.html").read_text(encoding="utf-8")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(template.replace("__DATA__", json.dumps(data, separators=(",", ":"))), encoding="utf-8")
    queue = sum(len(layers.resolve(s, suggestions, layers.load_labels())[1]) for s in sheets)
    print(f"{args.out}: {len(sheets)} sheets, {queue} indices awaiting review")


def cmd_layers_export(args):
    layers, sheets, suggestions = _layer_inputs()
    labels = layers.load_labels(args.labels)
    names = _member_names()
    out = args.out
    manifest = {"schema": "fforacle.recreation.layer_library/1", "labels": str(args.labels.relative_to(ROOT)) if args.labels.is_relative_to(ROOT) else str(args.labels),
                "groups": {k: list(v) for k, v in layers.GROUPS.items()}, "sheets": []}
    for s in sheets:
        roles, queue = layers.resolve(s, suggestions, labels)
        folder = out / s["key"].replace(":", "_")
        folder.mkdir(parents=True, exist_ok=True)
        files = {}
        for m in s["members"]:
            for group, image in layers.layer_images(s, m, roles).items():
                if image.getbbox():
                    path = folder / f"m{m}_{group}.png"
                    image.save(path)
                    files.setdefault(str(m), {})[group] = path.relative_to(out).as_posix()
        manifest["sheets"].append({"key": s["key"], "kind": s["kind"], "entry": s["entry"], "slots": s["slots"],
                                   "members": {str(m): names.get(m, str(m)) for m in s["members"]},
                                   "roles": {str(k): r for k, r in roles.items()}, "unreviewed": queue,
                                   "reviewed": s["key"] in labels, "files": files})
    (out / "layer_library.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    pending = sum(1 for sh in manifest["sheets"] if sh["unreviewed"])
    print(f"{out}: {len(sheets)} sheets, {pending} with unreviewed indices")


def cmd_ramp(args):
    from ffd.recreation import compose, layers
    if args.part not in layers.GROUPS and args.part not in layers.ROLES:
        raise SystemExit(f"{args.part}: use a layer group ({', '.join(layers.GROUPS)}) or role ({', '.join(layers.ROLES)})")
    colours = [compose.hex_rgb(c) for c in args.colours]
    path = args.file
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema": compose.RAMPS_SCHEMA, "ramps": {}}
    data["ramps"].setdefault(args.name, {})[args.part] = ["#%02x%02x%02x" % c for c in sorted(colours, key=compose.luminance)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    compose.load_ramps(path)
    print(f"{path}: ramp {args.name} / {args.part} = {data['ramps'][args.name][args.part]}")


def cmd_compose(args):
    from ffd.ports.approved import approved_catalog
    raw = json.loads(args.source.read_text(encoding="utf-8"))
    recipe = raw.get("composition") if "composition" in raw else raw
    if not recipe or recipe.get("schema") != "fforacle.recreation.composition/1":
        raise SystemExit(f"{args.source}: no composition recipe (export retail layers that all come from one drawing)")
    entry, palette = int(recipe["entry"]), int(recipe.get("palette", 0))
    approved = [i for i in approved_catalog().items if i.kind == "character" and int(i.source.get("entry", -1)) == entry]
    template = approved[0].to_json() if approved else {"kind": "character", "options": {}, "target": {"id": entry, "mode": "replace"}}
    source = {"slot": recipe["slot"], "pack": "chpk.dat", "entry": entry, "palette": palette,
              "compose": {"schema": recipe["schema"], "groups": recipe["groups"]}}
    target = {"id": args.target_id if args.target_id is not None else template["target"].get("id", entry),
              "variant": args.variant if args.variant is not None else palette, "mode": args.mode}
    groups = ", ".join(f"{g}: {json.dumps(v, sort_keys=True)}" for g, v in recipe["groups"].items())
    item = {"id": f"g3-{entry}-{palette}-{target['id']}_{target['variant']}", "enabled": False, "kind": "character",
            "source": source, "target": target, "options": dict(template.get("options") or {}),
            "note": f"[recreation G3] Mobile chpk {entry} drawing recoloured by layer ({groups})."
                    + ("" if approved else " No approved recipe for this drawing: default options.")}
    out = args.out
    data = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {"format": "fforacle-ports", "version": 1, "items": []}
    data["items"] = [i for i in data["items"] if i["id"] != item["id"]] + [item]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"{out}: {item['id']} -> fldchr{target['id']}_{target['variant']} ({len(data['items'])} compositions)")


def cmd_review(args):
    from ffd.recreation import review_loop
    drafts = review_loop.draft_files() + list(args.portset or [])
    result = review_loop.run(args.feedback, drafts)
    composed = [r["item"] for r in result["accepted"].values() if r["item"].source.get("compose")]
    if composed:
        from ffd.recreation import compose
        base, sources, _ = inputs.load()
        for item in composed:
            item.source["compose"] = compose.freeze(item.source, sources, base)
    try:
        _, requests = review_loop.promotion_plan(result, review_loop.raw_catalog(review_loop.CATALOG))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    review_loop.write(result)
    counts = {k: len(v) for k, v in result.items()}
    print(f"verdicts from {args.feedback}: {counts}")
    for c in result["conflicts"]:
        print(f"  conflict {c['asset']}: {c['reason']} ({', '.join(c['recipes'])})")
    for u in result["unmatched"][:20]:
        print(f"  unmatched {u['decision']} {u['asset']} recipe {u['recipe']} ({u['file']})")
    print(review_loop.STATE)
    if requests:
        print("Protected outputs need separate review:")
        print(json.dumps(requests, indent=2))
    if args.promote and result["accepted"]:
        overrides = json.loads(args.overrides.read_text(encoding="utf-8")) if args.overrides else []
        try:
            added, disabled = review_loop.promote(result, overrides=overrides)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        print(f"promoted {len(added)} recipes into {review_loop.CATALOG.name}; disabled {len(disabled)} superseded: {', '.join(disabled) or '-'}")


def cmd_remaster(args):
    from ffd.recreation import remaster
    report = remaster.scan()
    remaster.save_report(report)
    conversions = remaster.prior_conversions()
    states = Counter()
    needs_review = 0
    for row in report["rows"]:
        try:
            state, _ = remaster.queue_review(row, conversions)
        except (OSError, ValueError):
            state = "invalid"
        states[state] += 1
        needs_review += remaster.needs_review(row, state)
    print(remaster.REPORT)
    print("Review queue", dict(states))
    print("Needs review", needs_review)
    print(sum(s["decoded"] for s in report["sources"]), "Mobile occurrences")
    print("Layout warnings", sum(len(s["warnings"]) for s in report["sources"]))
    for label in ("all", "RECREATIONS", "STAND-INS", "unlisted"):
        rows = [r for r in report["rows"] if label == "all" or r["declared"] == label]
        checks = [c for r in rows for c in r["region_checks"]]
        print(label, len(rows), dict(Counter(r["comparison"] for r in rows)),
              "locked", sum(bool(r["protected"]) for r in rows),
              "unlocked with missing slot and fitting rectangles",
              sum(not r["protected"] and any(b["fits"] for b in r["missing_bindings"]) for r in rows))
        print("  Donor record 1 comparisons", len(checks), "sheets",
              dict(Counter(p["comparison"] for c in checks for p in c["parts"])))
    for row in report["rows"]:
        if row["target"] == "fldchr190_0":
            print(row["path"], row["comparison"], row["note"], "missing bindings", len(row["missing_bindings"]))
            for check in row["region_checks"]:
                print("Donor record 1", check["hits"], "hits in", check["visible"], "visible regions")
    if args.view:
        from ffd.recreation.remaster_view import Review
        from ffd.gui_stub import tk
        root = tk.Tk()
        root.withdraw()
        root.wait_window(Review(root, report))
        root.destroy()


def generate_target(item):
    s = item.source
    return s.get("stem") or item.id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    rm = sub.add_parser("remaster", help="compare local external character references with Mobile sources")
    rm.add_argument("--view", action="store_true", help="open visual review after scanning")
    rm.set_defaults(func=cmd_remaster)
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
    lp = sub.add_parser("layers-page", help="M3: index-role label page for Mobile party sheets")
    lp.add_argument("--out", type=Path, default=ROOT / "baked/Recreation review/Layer labels.html")
    lp.add_argument("--storage-key", default="fforacle-layer-labels")
    lp.set_defaults(func=cmd_layers_page)
    le = sub.add_parser("layers-export", help="M3: cut party sheets into body / identity / outfit / prop layers")
    le.add_argument("--labels", type=Path, default=ROOT / "local/recreation/layer_labels.json")
    le.add_argument("--out", type=Path, default=ROOT / "local/recreation/layers")
    le.set_defaults(func=cmd_layers_export)
    ra = sub.add_parser("ramp", help="M4: add a named custom ramp (dark to light) for a layer group or role")
    ra.add_argument("name")
    ra.add_argument("part", help="layer group (body, identity, outfit, prop) or role (skin, hair, ...)")
    ra.add_argument("colours", nargs="+", help="#rrggbb colours")
    ra.add_argument("--file", type=Path, default=ROOT / "local/recreation/ramps.json")
    ra.set_defaults(func=cmd_ramp)
    co = sub.add_parser("compose", help="G3: Ports recipe from a Creator retail export or a composition JSON")
    co.add_argument("--from", dest="source", type=Path, required=True)
    co.add_argument("--target-id", type=int)
    co.add_argument("--variant", type=int)
    co.add_argument("--mode", choices=("replace", "add"), default="replace")
    co.add_argument("--out", type=Path, default=ROOT / "local/recreation/g3_compositions.json")
    co.set_defaults(func=cmd_compose)
    rv = sub.add_parser("review", help="M5: apply saved review verdicts (accept, fix queue, keep Android)")
    rv.add_argument("--feedback", type=Path, default=ROOT / "local/asset_review/feedback")
    rv.add_argument("--portset", type=Path, action="append", help="extra draft portsets to match verdicts against")
    rv.add_argument("--promote", action="store_true", help="append accepted recipes to data/approved_ports.json")
    rv.add_argument("--overrides", type=Path, help="separate JSON array of reviewed replacement decisions")
    rv.set_defaults(func=cmd_review)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
