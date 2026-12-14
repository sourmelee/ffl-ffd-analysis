#!/usr/bin/env python3
"""Refresh the permanent graphics review from local inputs and saved port sets."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys
from tempfile import NamedTemporaryFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ffd.ports import build
from ffd.ports.android import AndroidBase
from ffd.ports.approved import CATALOG, REVIEW_CATALOG, approved_catalog, bind_source
from ffd.ports.convert import convert_item
from ffd.ports.model import PortSet, effective_options, load_portset, target_stem
from ffd.ports.session import slot_label
from ffd.ports.sources import MobileSources, jar_files

DEFAULT_OUTPUT = ROOT / "baked" / "Unified graphics review" / "Review comparisons.html"
TEMPLATE = Path(__file__).with_name("asset_review")
LEGACY = re.compile(r'<script[^>]*\bid="(?:gallery|comparison)-data"[^>]*>(.*?)</script>', re.S)
STATUS_ORDER = {"Approved": 0, "Draft": 1, "Saved option": 2}
KIND_GROUPS = {"battle_bg": "Battle backgrounds", "tileset": "Tilesets",
               "character": "Characters", "monster": "Monsters", "effect": "Battle effects",
               "battle_ui": "UI", "weapons": "Weapons", "picture": "Standalone images"}


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()[:32]


def group_for(stem, kind=None):
    for prefix, group in (("fldchr", "Characters"), ("efcimg0_", "Weapons"),
                          ("efcimg", "Battle effects"), ("feimg", "Field graphics"),
                          ("btlbg", "Battle backgrounds"), ("sysimg", "UI"),
                          ("mon", "Monsters"), ("mc", "Tilesets")):
        if stem.startswith(prefix):
            return group
    return KIND_GROUPS.get(kind, "Standalone images")


def source_label(source):
    if "bank" in source:
        return f"{source.get('slot', '')} btlefc {source['bank']}:{source['entry']} · palette {source.get('variant', -1)}"
    if "entry" in source:
        return f"{source.get('slot', '')} {source.get('pack', '')} {source['entry']} · palette {source.get('palette', 0)}"
    return source.get("slot", "")


def recipe_key(item):
    source = dict(item.source)
    if "slot" in source:
        source["slot"] = "".join(slot_label(source["slot"]).split()).casefold()
    opts = effective_options(item)
    for key in ("spec", "tileset_layout"):
        value = opts.get(key)
        if isinstance(value, str) and value != "auto":
            path = Path(value)
            if not path.is_file() and key == "spec":
                path = ROOT / "ffd" / "sprites" / "mappings" / path
            if path.is_file():
                opts[key] = digest(json.loads(path.read_text(encoding="utf-8")))
    return digest([item.kind, source, {"mode": "replace", **item.target}, opts])


class Gallery:
    def __init__(self, image_dir):
        self.image_dir = image_dir
        self.rows = {}
        self.options = {}
        self.image_dir.mkdir(parents=True, exist_ok=True)

    def picture(self, image, *, regions=(), size=None):
        if image is None:
            return None
        image = image.convert("RGBA")
        content = hashlib.sha256(str(image.size).encode() + image.tobytes()).hexdigest()[:32]
        path = self.image_dir / f"{content}.webp"
        if not path.is_file():
            # A completed image is immutable and is shared by all matching options.
            temp = path.with_suffix(".tmp")
            image.save(temp, format="WEBP", lossless=True, method=0)
            temp.replace(path)
        return {"src": f"{self.image_dir.name}/{path.name}", "revision": content,
                "size": size or list(image.size), "regions": regions}

    def row(self, stem, group=None):
        return self.rows.setdefault(stem, {"id": stem, "group": group or group_for(stem),
                                           "original": None, "options": [], "note": ""})

    def add(self, row, *, option_id, status, label, origin, **fields):
        key = (row["id"], option_id)
        if key in self.options:
            current = self.options[key]
            if origin not in current["origins"]:
                current["origins"].append(origin)
            if fields.get("image") is not None and current.get("image") is None:
                current.update(fields)
            if fields.get("views"):
                views = current.get("views", [])
                current["views"] = list({digest(view): view for view in [*views, *fields["views"]]}.values())
            if STATUS_ORDER[status] < STATUS_ORDER[current["status"]]:
                current.update(status=status, label=label)
            return
        option = {"id": option_id, "label": label, "status": status, "origins": [origin], **fields}
        self.options[key] = option
        row["options"].append(option)

    def import_legacy(self, payload, origin):
        images = payload["images"]
        pictures = {}

        def pic(value):
            if isinstance(value, int):
                value = {"image": value}
            if not isinstance(value, dict):
                return None
            index = value.get("image")
            if not isinstance(index, int) or not 0 <= index < len(images):
                return None
            if index not in pictures:
                url = images[index]
                if not isinstance(url, str) or not url.startswith("data:image/"):
                    return None
                with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as image:
                    pictures[index] = self.picture(image)
            return {**pictures[index], "regions": value.get("regions", []),
                    "size": value.get("size") or pictures[index]["size"]}

        for old in payload["rows"]:
            stem = old.get("stem")
            if not stem:
                continue
            row = self.row(stem, old.get("group"))
            original = pic(old.get("original"))
            row["original"] = row["original"] or original
            row["note"] = row["note"] or old.get("note", "")
            for option in old.get("options", ()):
                image = pic(option)
                label = option.get("label") or "Saved comparison"
                if image is None or (label.casefold() == "saved mobile output" and original
                                     and image["revision"] == original["revision"]):
                    continue
                views = []
                for view in option.get("views", ()):
                    sides = [pic(side) for side in view.get("sides", view.get("images", ()))]
                    if any(sides):
                        views.append({"label": view["label"], "note": view.get("note", ""),
                                      "pictures": [{"label": name, "picture": side}
                                                   for name, side in zip(("Android", "Candidate"), sides) if side]})
                note = option.get("note", "")
                identity = digest([label, image["revision"], note])
                status = "Saved option" if option.get("status", old.get("status")) == "Approved" else "Draft"
                self.add(row, option_id=f"saved-{identity}", status=status, label=label, origin=origin,
                         note=note, image=image, views=views, metrics=option.get("metrics"))

    def import_comparisons(self, comparisons, origin):
        def pic(url):
            if not isinstance(url, str) or not url.startswith("data:image/"):
                return None
            with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as image:
                return self.picture(image)

        for saved in comparisons:
            if not isinstance(saved, dict) or not saved.get("stem"):
                continue
            stem, _, suffix = saved["stem"].partition(" · ")
            row = self.row(stem, saved.get("group"))
            left, right = pic(saved.get("left")), pic(saved.get("right"))
            if right is None or (left and right["revision"] == left["revision"]):
                continue
            left_label = saved.get("leftLabel") or "Earlier Android preview"
            right_label = saved.get("rightLabel") or "Earlier conversion"
            label = suffix or right_label
            note = saved.get("note", "")
            if not suffix and ("android" in left_label.casefold() or not saved.get("leftLabel")):
                row["original"] = row["original"] or left
            pictures = [{"label": name, "picture": image}
                        for name, image in ((left_label, left), (right_label, right)) if image]
            view = {"label": label, "note": note, "pictures": pictures}
            identity = digest([label, right["revision"], note])
            status = "Draft" if "review" in saved.get("status", "").lower() else "Saved option"
            self.add(row, option_id=f"saved-{identity}", status=status, label=label, origin=origin,
                     note=note, image=right, views=[view], detail_only=bool(suffix))

    def ordered(self):
        for row in self.rows.values():
            row["options"].sort(key=lambda option: (STATUS_ORDER[option["status"]], option["image"] is None,
                                                     option["id"].startswith("saved-")))
        return sorted(self.rows.values(), key=lambda row: (row["group"], row["id"]))


def legacy_data(path):
    match = LEGACY.search(path.read_text(encoding="utf-8"))
    if match:
        payload = json.loads(match[1])
        if isinstance(payload, list) or isinstance(payload, dict) and {"images", "rows"} <= payload.keys():
            return payload
    return None


def import_snapshots(gallery, output, history, backup):
    migrated = False
    if output.is_file():
        data = legacy_data(output)
        if isinstance(data, dict):
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                atomic_text(backup, output.read_text(encoding="utf-8"))
            gallery.import_legacy(data, "Original unified review")
            migrated = True
        elif "<!-- fforacle-permanent-review -->" not in output.read_text(encoding="utf-8")[:1024]:
            raise ValueError(f"Unrecognized existing review page: {output}")
    for path in [backup, *sorted(history.glob("*/*.html"))]:
        if path.resolve() == output.resolve() or (path == backup and migrated) or not path.is_file():
            continue
        payload = legacy_data(path)
        if payload is not None:
            name = "Original unified review" if path == backup else f"{path.parent.name} / {path.name}"
            if isinstance(payload, list):
                gallery.import_comparisons(payload, name)
            else:
                gallery.import_legacy(payload, name)


def read_items(approved_path, draft_paths, history, extras):
    yield from ((item, "Approved", approved_path.name) for item in approved_catalog().items)
    inputs = [(p, "Draft") for p in [*draft_paths, *extras] if p.is_file()]
    inputs += [(p, "Saved option") for p in sorted(history.glob("*.json"))]
    inputs += [(p, "Saved option") for p in sorted(history.glob("*/*.json"))]
    for path, status in inputs:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("format") != "fforacle-ports":
            continue
        portset = load_portset(path)
        for item in portset.items:
            spec = item.options.get("spec")
            if isinstance(spec, str) and (path.parent / spec).is_file():
                item.options["spec"] = str((path.parent / spec).resolve())
            origin = path.name if status == "Draft" else f"{path.parent.name} / {path.name}"
            review = status == "Draft" or not item.enabled or bool(re.search(r"review|candidates", path.stem, re.I))
            yield item, "Draft" if review else status, origin


def effect_preview(item, plan, sources, base):
    from ffd.ports import effects

    source = item.source
    result = plan.effects[0][1]
    trace = effects.trace_effect(sources.files(source["slot"]), source["bank"], source["entry"],
                                 source.get("variant", -1), render=True,
                                 monster=item.options.get("monster"))
    if trace.length <= 0:
        raise ValueError("No Mobile effect frames")
    frame_ids = sorted({round((trace.length - 1) * index / 4) for index in range(5)})
    original = effects.BaseAssets(base)
    images = effects.preview(trace, effects.OverlayAssets(plan.raw, original), result.target,
                             len(result.conversion.kept_layers), original, frames=frame_ids, marks=False)
    width, height = (int(extent * 0.5) for extent in effects.ANDROID_VIEW)
    rendered = {}
    for name, frames in images.items():
        if frames:
            regions = [[f"Sample frame {frame}", index * (width + 2), 0, width, height]
                       for index, frame in enumerate(frame_ids[:len(frames)])]
            rendered[name] = (effects.contact_sheet({name: frames}), regions)
    return rendered


def render_options(item, sources, base, context):
    """Yield each output of a recipe, including companion and grouped textures."""
    stem = target_stem(item)
    if stem and item.kind not in {"effect", "battle_ui", "weapons"}:
        converted = convert_item(item, sources, base, context, encode_files=False)
        yield stem, converted.image, converted.source_image, None, converted.notes or [], {}
        for extra in converted.extra:
            yield extra.stem, extra.image, None, None, ["Companion of " + stem], {}
        return

    preview_item = deepcopy(item)
    preview_item.enabled = True
    result = build.plan(PortSet(items=[preview_item]), sources, base, context, strict=True)
    if result.errors:
        raise ValueError(result.errors[0])
    if item.kind == "effect" and result.effects:
        images = effect_preview(item, result, sources, base)
        if "converted" not in images:
            raise ValueError("No rendered effect frames")
        bank, entry = result.effects[0][1].target
        image = lambda name: images.get(name, (None, []))[0]
        yield f"Effect {bank}:{entry}", image("converted"), image("mobile"), image("android"), [
            "Static sampled frames. The converted preview omits actor sprites and preserved Android layers."], {
                name: value[1] for name, value in images.items()}
    elif item.kind == "battle_ui" and result.ui:
        for name, image in result.ui[1].sheets.items():
            yield name, image, None, None, result.ui[1].notes, {}
    elif item.kind == "weapons" and result.weapons:
        for name, texture in result.weapons[1].textures.items():
            yield name, texture.image, None, None, [f"Mobile weapon picture {texture.source} ({texture.how})"], {}
    else:
        for image in result.converted:
            yield image.stem, image.image, image.source_image, None, image.notes or [], {}


def item_target(item):
    if item.kind == "effect":
        return f"Effect {item.target['bank']}:{item.target.get('entry', 'new')}"
    return target_stem(item) or item.id


def import_recipes(gallery, recipes, sources, base, context):
    seen = {}
    for item, status, origin in recipes:
        key = recipe_key(item)
        label = {"Approved": "Approved recipe", "Draft": "Draft recipe", "Saved option": "Saved recipe"}[status]
        results = seen.get(key)
        if results is None:
            fields = {"source": source_label(item.source), "recipe": item.id,
                      "note": item.note, "image": None}
            results = []
            try:
                if sources is None:
                    raise LookupError("Game inputs were omitted from this refresh.")
                bound = bind_source(item, sources, context)
                for stem, image, donor, original, notes, anchors in render_options(bound, sources, base, context):
                    row = gallery.row(stem, group_for(stem, item.kind))
                    # Keep legacy pose/frame bounds on the matching original and final atlas.
                    reference = row["original"]
                    if reference is None:
                        original_image = original if original is not None else base.original_image(stem)
                        row["original"] = gallery.picture(original_image, regions=anchors.get("android", []))
                    regions = anchors.get("converted") or (
                        reference["regions"] if reference and list(image.size) == reference["size"] else [])
                    results.append((row, {**fields, "image": gallery.picture(image, regions=regions),
                                          "donor": gallery.picture(donor, regions=anchors.get("mobile", [])),
                                          "render_notes": notes}))
                if not results:
                    raise LookupError("The recipe yielded no visible output.")
            except (KeyError, ValueError, OSError, LookupError, IndexError, TypeError, RuntimeError, struct.error) as exc:
                stem = item_target(item)
                message = str(exc)
                for path in [ROOT, ROOT.parent, Path.home()]:
                    message = message.replace(str(path), "<local input>").replace(path.as_posix(), "<local input>")
                results.append((gallery.row(stem, group_for(stem, item.kind)), {**fields, "error": message}))
            seen[key] = results
        for row, fields in results:
            gallery.add(row, option_id=f"recipe-{key}", status=status, label=label, origin=origin, **fields)
    return len(seen)


def atomic_text(path, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        temp.write(content)
    try:
        if tmp.stat().st_size != len(content.encode()):
            raise OSError(f"Incomplete review write: {tmp.name}")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


DATA_BLOCK = re.compile(r'(<script type="application/json" id="review-data">)(.*?)(</script>)', re.S)


def retemplate(path):
    """Rebuild a generated review page around its existing data with the current template."""
    html = path.read_text(encoding="utf-8")
    match = DATA_BLOCK.search(html)
    if match is None:
        raise ValueError(f"No review data in {path}")
    head = re.search(r"<title>(.*?)</title>", html)
    title = re.search(r"<h1>(.*?)</h1>", html)
    key = re.search(r'const storageKey = "([^"]+)";', html)
    page = (TEMPLATE / "page.html").read_text(encoding="utf-8")
    page = page.replace("/* REVIEW_CSS */", (TEMPLATE / "page.css").read_text(encoding="utf-8"))
    script = (TEMPLATE / "page.js").read_text(encoding="utf-8")
    if key:
        script = script.replace('const storageKey = "fforacle-unified-review-v2";', f'const storageKey = "{key[1]}";')
    page = page.replace("/* REVIEW_SCRIPT */", script)
    page = DATA_BLOCK.sub(lambda m: m[1] + match[2] + m[3], page, count=1)
    if head:
        page = re.sub(r"<title>.*?</title>", lambda m: f"<title>{head[1]}</title>", page, count=1)
    if title:
        page = re.sub(r"<h1>.*?</h1>", lambda m: f"<h1>{title[1]}</h1>", page, count=1)
    atomic_text(path, page)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--retemplate", type=Path, action="append", default=[],
                        help="rebuild an existing review page with the current template, keeping its data")
    parser.add_argument("--history", type=Path, default=ROOT / "baked")
    parser.add_argument("--legacy-backup", type=Path, default=ROOT / "local/asset_review/legacy-unified.html")
    parser.add_argument("--portset", type=Path, action="append", default=[])
    parser.add_argument("--sp-dir", type=Path)
    parser.add_argument("--raw-dir", type=Path)
    parser.add_argument("--proper", type=Path)
    parser.add_argument("--jar", type=Path)
    args = parser.parse_args(argv)
    if args.retemplate:
        for path in args.retemplate:
            retemplate(path)
            print(path)
        return
    for p in [args.sp_dir, args.raw_dir, args.proper, args.jar, *args.portset]:
        if p and not p.exists():
            parser.error(f"Missing input: {p}")

    output = args.out.resolve()
    gallery = Gallery(output.parent / "review-images")
    import_snapshots(gallery, output, args.history, args.legacy_backup)
    print(f"Loaded {len(gallery.rows)} assets from saved comparisons.", flush=True)

    base = AndroidBase.from_folders(args.raw_dir, args.proper)
    paths = {slot_label(path.stem): str(path) for path in sorted(args.sp_dir.glob("*.sp"))} if args.sp_dir else {}
    source_files = base.raw if base.raw is not None else base.proper
    sources = MobileSources.from_paths(paths, source_files, jar_files(args.jar)) if (paths or source_files) else None
    builds = json.loads((ROOT / "data/custom_palettes.json").read_text(encoding="utf-8"))
    context = {"sp_paths": paths, "tileset_builds": builds}
    drafts = [REVIEW_CATALOG, ROOT / "data/asset_review_candidates.json",
              ROOT / "data/palette_shape_candidates.json"]
    recipes = read_items(CATALOG, drafts, args.history, args.portset)
    count = import_recipes(gallery, recipes, sources, base, context)

    # A fresh checkout can also inventory known Android graphics without an old gallery.
    for stem in sorted(base.stems()):
        if not re.match(r"^(?:mc\d|fldchr\d|mon\d|btlbg\d|feimg\d|efcimg\d|sysimg\d)", stem):
            continue
        row = gallery.row(stem)
        if row["original"] is None:
            row["original"] = gallery.picture(base.original_image(stem))

    rows = gallery.ordered()
    data = json.dumps({"assets": rows}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = (TEMPLATE / "page.html").read_text(encoding="utf-8")
    html = html.replace("/* REVIEW_CSS */", (TEMPLATE / "page.css").read_text(encoding="utf-8"))
    html = html.replace("/* REVIEW_SCRIPT */", (TEMPLATE / "page.js").read_text(encoding="utf-8"))
    html = html.replace("/* REVIEW_DATA */", data)
    atomic_text(output, html)
    statuses = Counter(option["status"] for row in rows for option in row["options"])
    unavailable = sum(bool(option.get("error")) for row in rows for option in row["options"])
    print(f"{len(rows)} assets, {count} distinct recipes, {dict(statuses)} options, {unavailable} recipe render errors.")
    print(output)


if __name__ == "__main__":
    main()
