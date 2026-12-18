"""Compare existing external character sheets with recovered Mobile sources."""
from collections import Counter, defaultdict
from io import BytesIO
import json
from pathlib import Path
import re
import zlib

import numpy as np
from PIL import Image

from ..character_workshop.core import digest, identity
from ..character_workshop.inventory import load_source
from ..character_workshop.native_layout import NativeLayouts
from ..correlation.ground_truth import verdicts
from ..mobile.images import entry_blob, entry_image, iter_entries
from ..ports.model import load_portset, target_stem
from ..ports.session import slot_label
from .review_loop import CATALOG, FEEDBACK, ROOT, draft_files, load_drafts, outputs

WORKSPACE = ROOT.parent
CHARACTERS = WORKSPACE / "other_projects/FFD-pixel-remaster/assets/imode_extract/sprites/characters"
LOCAL = ROOT / "local/recreation/remaster"
REPORT = LOCAL / "characters.json"
SCHEMA = "fforacle.external-characters/1"
DECISIONS = ("accept-reference", "needs-changes", "reject")
NAME = re.compile(r"(\d+)_(\d+)\.png")
FIELD_TARGET = re.compile(r"fldchr\d+_\d+")


def read_png(path):
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError(f"Oversize sheet: {path.name}")
    raw = path.read_bytes()
    with Image.open(BytesIO(raw)) as im:
        if im.format != "PNG" or max(im.size) > 2048 or getattr(im, "n_frames", 1) != 1:
            raise ValueError(f"Unsupported sheet: {path.name}")
        return im.convert("RGBA"), digest(raw)


def pixels(image):
    data = np.array(image.convert("RGBA"))
    data[data[:, :, 3] == 0] = 0
    header = np.array(image.size, dtype=">u4").tobytes()
    return digest(header + data[:, :, 3].tobytes()), digest(header + data.tobytes()), data


def compare(image, bank):
    """Test whether one output colour per source index explains the whole sheet."""
    shape, exact, rgba = pixels(image)
    if shape not in bank:
        return "different silhouette", []
    if exact in bank[shape]:
        return "exact visible pixels", [source for source, _ in bank[shape][exact]]
    colors = rgba.view(np.uint32).reshape(-1)
    donors = []
    for matches in bank[shape].values():
        for source, indices in matches:
            if indices is None:
                continue
            _, first, inverse = np.unique(indices, return_index=True, return_inverse=True)
            if np.array_equal(colors[first][inverse.reshape(-1)], colors):
                donors.append(source)
    return ("palette consistent" if donors else "same silhouette only"), donors


def add_regions(regions, sheet, source, layout):
    """Compare like positions only, using record 1 of actual Mobile field owners."""
    if ("boot_data.dat", 1) not in layout.owners.get((source["entry"], source["palette"]), {}):
        return
    animation = layout.record("boot_data.dat", 1)
    if not animation or not animation.sprites:
        return
    boxes = tuple((x, y, x+w, y+h) for x, y, w, h, slot in animation.sprites
                  if slot == 0 and 0 <= x < x+w and 0 <= y < y+h)
    if len(boxes) != len(animation.sprites):
        return
    by_box = regions.setdefault(boxes, [defaultdict(dict) for _ in boxes])
    for box, bank in zip(boxes, by_box):
        # Many real owners use only the first rows of this shared animation.
        if box[2] > sheet.width or box[3] > sheet.height:
            continue
        part = sheet.crop(box)
        shape, exact, rgba = pixels(part)
        if rgba[:, :, 3].any():
            idx = np.asarray(part).reshape(-1) if part.mode == "P" else None
            bank[shape].setdefault(exact, []).append((source, idx))


def region_evidence(image, regions):
    summaries = []
    for boxes, banks in regions.items():
        if image.width != max(b[2] for b in boxes) or image.height > max(b[3] for b in boxes):
            continue
        parts = []
        for index, (box, bank) in enumerate(zip(boxes, banks)):
            if box[3] > image.height:
                continue
            part = image.crop(box)
            if not part.getchannel("A").getbbox():
                continue
            comparison, donors = compare(part, bank)
            silhouette_entries = []
            if comparison == "same silhouette only":
                shape, _, _ = pixels(part)
                silhouette_entries = sorted({source["entry"] for matches in bank[shape].values()
                                             for source, _ in matches})
            parts.append(dict(index=index, comparison=comparison, donors=donors,
                              silhouette_only_entries=silhouette_entries))
        summaries.append(dict(record=1, rectangles=len(boxes), visible=len(parts),
                              hits=sum(bool(p["donors"]) for p in parts), parts=parts))
    return summaries


def mobile_evidence(directory):
    bank, gaps, sources = defaultdict(dict), defaultdict(list), []
    regions = {}
    for sp in sorted(directory.glob("*.sp")):
        files, sha, _ = load_source(sp, "mobile")
        pack = files["chpk.dat"]
        warnings = []
        layouts = NativeLayouts("mobile", files, lambda name, msg: warnings.append(f"{name}: {msg}"))
        count = 0
        for entry, variants, _ in iter_entries(pack):
            for palette in range(variants):
                sheet = entry_image(pack, entry, palette, indexed=True)
                if sheet is None:
                    continue
                shape, exact, _ = pixels(sheet)
                indices = np.asarray(sheet).reshape(-1) if sheet.mode == "P" else None
                source = dict(slot=sp.name, entry=entry, palette=palette)
                bank[shape].setdefault(exact, []).append((source, indices))
                add_regions(regions, sheet, source, layouts)
                count += 1
        for key, records in layouts.owners.items():
            if key[0] <= 0 or entry_blob(pack, key[0]) is not None:
                continue
            for (member, record), owners in records.items():
                if member != "boot_data.dat":
                    continue
                anim = layouts.record(member, record)
                if anim and anim.sprites:
                    gaps[key].append((sp.name, sha, record, sorted(owners), anim.sprites))
        sources.append(dict(file=sp.name, sha256=sha, decoded=count, warnings=warnings))
    if not sources or not bank:
        raise ValueError("No decoded Mobile character sources")
    return sources, bank, gaps, regions


def annotations(folder):
    notes = {}
    for name in ("RECREATIONS", "STAND-INS"):
        for line in (folder / (name + ".txt")).read_text(encoding="utf-8-sig").splitlines():
            path, sep, note = line.partition(".png:")
            if sep:
                key = path.strip().replace("\\", "/") + ".png"
                if key in notes:
                    raise ValueError(f"Multiple declarations for {key}")
                notes[key] = (name, note.strip())
    return notes


def scan(folder=CHARACTERS, scratchpads=WORKSPACE / "Mobile/Scratchpads",
         android=WORKSPACE / "Android/proper_obb", catalog=CATALOG, drafts=None):
    folder = folder.resolve()
    notes = annotations(folder)
    files = sorted(folder.rglob("*.png"), key=lambda f: (f.name != "190_00.png", f.as_posix()))
    if not files:
        raise ValueError("No character sheets found")
    sources, bank, gaps, regions = mobile_evidence(scratchpads)
    locked, alternatives = defaultdict(list), defaultdict(list)
    for item in load_portset(catalog).items:
        if item.enabled:
            for stem in outputs(item):
                locked[stem].append(item.id)
    for path in draft_files() if drafts is None else drafts:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("format") != "fforacle-ports":
            continue
        for item in load_portset(path).items:
            if item.kind == "character":
                alternatives[target_stem(item)].append(item.id)
    rows = []
    for path in files:
        match = NAME.fullmatch(path.name)
        if not match or not path.resolve().is_relative_to(folder):
            raise ValueError(f"Unexpected character file: {path}")
        key = tuple(map(int, match.groups()))
        target = f"fldchr{key[0]}_{key[1]}"
        relative = path.relative_to(folder).as_posix()
        declared, note = notes.pop(relative, ("unlisted", ""))
        image, sha = read_png(path)
        tags = {key: image.info[key] for key in ("ffd-recreation", "ffd-standin") if key in image.info}
        expected = {"RECREATIONS": "ffd-recreation", "STAND-INS": "ffd-standin"}
        if tags and (declared not in expected or tags != {expected[declared]: note}):
            raise ValueError(f"Conflicting embedded provenance: {relative}")
        comparison, donors = compare(image, bank)
        original = android / (target + ".png")
        base, base_sha = read_png(original) if original.is_file() else (None, None)
        bindings = []
        for slot, source_sha, record, owners, sprites in gaps.get(key, ()):
            fits = all(s == 0 and 0 <= x < x+w <= image.width and 0 <= y < y+h <= image.height
                       for x, y, w, h, s in sprites)
            bindings.append(dict(slot=slot, sha256=source_sha, record=record, owners=owners,
                                 rectangles=len(sprites), fits=fits))
        row = dict(path=relative, sha256=sha, size=list(image.size), target=target,
                   android_sha256=base_sha, android_size=list(base.size) if base else None,
                   declared=declared, note=note, embedded=bool(tags), comparison=comparison,
                   donors=donors, protected=locked[target],
                   alternatives=sorted(set(alternatives[target])), missing_bindings=bindings,
                   region_checks=region_evidence(image, regions) if not donors else [])
        row["revision"] = identity([SCHEMA, row, [s["sha256"] for s in sources]])
        rows.append(row)
    if notes:
        raise ValueError(f"Declared files missing: {sorted(notes)}")
    rows.sort(key=lambda r: (r["target"] != "fldchr190_0", r["declared"] == "unlisted",
                             bool(r["protected"]), r["target"], r["path"]))
    return dict(schema=SCHEMA, folder=str(folder), scratchpads=str(scratchpads.resolve()),
                android=str(android.resolve()), catalog_sha256=digest(catalog.read_bytes()),
                sources=sources, rows=rows, counts=dict(Counter(r["comparison"] for r in rows)))


def save_report(report, path=REPORT):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if json.loads(tmp.read_text(encoding="utf-8")) != report:
        raise IOError("Incomplete character report")
    tmp.replace(path)


def review_path(row, directory=LOCAL):
    return directory / "reviews" / (row["revision"] + ".json")


def saved_review(row, directory=LOCAL):
    file = review_path(row, directory)
    if not file.exists():
        return None
    event = json.loads(file.read_text(encoding="utf-8"))
    if (not isinstance(event, dict) or event.get("revision") != row["revision"]
            or event.get("decision") not in DECISIONS
            or not all(isinstance(event.get(k), str) and event[k].strip() for k in ("reviewer", "reason"))
            or event.get("target") != row["target"] or event.get("path") != row["path"]):
        raise ValueError("Invalid reference review")
    return event


def review_state(row, directory=LOCAL):
    event = saved_review(row, directory)
    return event["decision"] if event else "pending"


def native_source(item):
    """Only whole donors can confirm a reference by matching its source."""
    source = item.source
    if "field_repair" in source or "field_effect" in source:
        return None
    if source.get("pack") == "chpk.dat" and not source.get("derive") and not source.get("compose"):
        return slot_label(source.get("slot", "")), source.get("entry"), source.get("palette", 0)
    return None


def prior_conversions(catalog=CATALOG, feedback=FEEDBACK, drafts=None):
    """Index previous character decisions without changing the report or review revisions."""
    def field_target(item):
        target = target_stem(item)
        if (item.kind in ("character", "picture") and item.target.get("mode", "replace") == "replace"
                and target and FIELD_TARGET.fullmatch(target)):
            return target

    approved, confirmed, approved_sources = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in load_portset(catalog).items:
        target = field_target(item)
        if item.enabled and target:
            approved[target].append((item, catalog.name))
            source = native_source(item)
            if source:
                approved_sources[source].append((target, item.id))
    decisions = verdicts(folders=[feedback])
    if decisions:
        known_drafts = load_drafts(draft_files() if drafts is None else drafts)
        keep_android = {row["asset"] for row in decisions.values() if row.get("decision") == "keep-android"}
        for row in decisions.values():
            target = row["asset"]
            if row.get("decision") != "confirm" or target in keep_android:
                continue
            found = known_drafts.get(row.get("recipe"))
            if found:
                item, _ = found
                if field_target(item) == target:
                    confirmed[target].append((item, row["file"]))
    return approved, confirmed, approved_sources


def prior_review(row, conversions):
    """A previous conversion confirms this sheet only if its source pixels match."""
    approved, confirmed, approved_sources = conversions
    target = row["target"]
    donors = {(slot_label(Path(d["slot"]).stem), d["entry"], d["palette"]) for d in row["donors"]}
    for index, state in ((approved, "approved match"), (confirmed, "previously confirmed")):
        for item, evidence in index.get(target, ()):
            source = item.source
            key = native_source(item)
            if row["comparison"] == "exact visible pixels" and key in donors:
                return state, f"{item.id} · {evidence} · {source['slot']} #{key[1]} p{key[2]}"
    if target in approved:
        return "conversion covered", "Approved conversion · " + ", ".join(item.id for item, _ in approved[target])
    if row["comparison"] == "exact visible pixels" and FIELD_TARGET.fullmatch(target):
        entry = int(target.removeprefix("fldchr").split("_")[0])
        matches = [
            f"{slot} #{entry} p{palette} → {destination} ({recipe})"
            for slot, donor_entry, palette in sorted(donors) if donor_entry == entry
            for destination, recipe in approved_sources.get((slot, donor_entry, palette), ())
        ]
        if matches:
            return "approved source", "Approved recipes using these Mobile pixels · " + " / ".join(matches)
    return "pending", ""


def queue_review(row, conversions, directory=LOCAL):
    event = saved_review(row, directory)
    if event:
        return event["decision"], f"{event['reviewer']} · {event['reason']}"
    return prior_review(row, conversions)


def needs_review(row, state):
    """Prioritize uncovered external artwork and plausible missing slots."""
    return (state == "pending" and not row["protected"]
            and (row["declared"] != "unlisted"
                 or any(b["fits"] for b in row["missing_bindings"])
                 or (row["android_size"] is not None and row["comparison"] != "exact visible pixels")))


def recovered_target_groups(report, conversions, directory=LOCAL):
    groups = defaultdict(list)
    for row in report["rows"]:
        if not (row["android_size"] and not row["protected"] and row["comparison"] == "exact visible pixels"):
            continue
        try:
            state, _ = queue_review(row, conversions, directory)
        except (OSError, ValueError):
            continue
        if state == "pending":
            groups[row["target"]].append(row)
    for target, rows in groups.items():
        # Each distinct donor set represents a different visible sheet. Show one copy of each.
        variants = {}
        for row in rows:
            variants.setdefault(identity(row["donors"]), row)
        yield dict(target=target, path=target, revision=identity(["recovered-target/1", target,
                   sorted(row["revision"] for row in rows)]), rows=rows, variants=list(variants.values()))


def decide_recovered_target(report, group, decision, reviewer, reason, directory=LOCAL, catalog=CATALOG):
    if decision not in DECISIONS or not reviewer.strip() or not reason.strip():
        raise ValueError("Choose a decision and enter a reviewer and rationale")
    current = {g["target"]: g for g in recovered_target_groups(report, prior_conversions(catalog), directory)}
    if current.get(group["target"]) != group:
        raise ValueError("Target evidence changed. Reload the review queue.")
    for row in group["variants"]:
        validate(report, row, catalog)
    # Validate duplicate PNGs too, since the decision covers all of them.
    for row in group["rows"]:
        if row not in group["variants"]:
            inspect_pair(report, row)
    write_review(group, decision, reviewer, reason, directory / "targets")


def inspect_pair(report, row):
    path = Path(report["folder"]) / row["path"]
    reference, sha = read_png(path)
    base = Path(report["android"]) / (row["target"] + ".png")
    android, base_sha = read_png(base) if base.is_file() else (None, None)
    if sha != row["sha256"] or base_sha != row["android_sha256"]:
        raise ValueError("Sheet changed. Rescan before review.")
    return reference, android


def validate(report, row, catalog):
    revision = identity([SCHEMA, {k: v for k, v in row.items() if k != "revision"},
                         [s["sha256"] for s in report["sources"]]])
    if report["schema"] != SCHEMA or revision != row["revision"]:
        raise ValueError("Reference evidence changed. Rescan before review.")
    if digest(catalog.read_bytes()) != report["catalog_sha256"]:
        raise ValueError("Catalog changed. Rescan before review.")
    notes = annotations(Path(report["folder"]))
    if notes.get(row["path"], ("unlisted", "")) != (row["declared"], row["note"]):
        raise ValueError("Provenance changed. Rescan before review.")
    for source in report["sources"]:
        if digest((Path(report["scratchpads"]) / source["file"]).read_bytes()) != source["sha256"]:
            raise ValueError("Scratchpad changed. Rescan before review.")
    inspect_pair(report, row)


def decide(report, row, decision, reviewer, reason, directory=LOCAL, catalog=CATALOG):
    if decision not in DECISIONS or not reviewer.strip() or not reason.strip():
        raise ValueError("Choose a decision and enter a reviewer and rationale")
    validate(report, row, catalog)
    write_review(row, decision, reviewer, reason, directory)


def write_review(row, decision, reviewer, reason, directory):
    event = dict(revision=row["revision"], target=row["target"], path=row["path"],
                 decision=decision, reviewer=reviewer.strip(), reason=reason.strip())
    file = review_path(row, directory)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("x", encoding="utf-8") as out:
        json.dump(event, out, indent=2)


def trainman_link(report, row, binding, directory=LOCAL, catalog=CATALOG):
    """Point to an existing reviewed file. No pixels or port recipes are written."""
    validate(report, row, catalog)
    if (row["protected"] or [b for b in row["missing_bindings"] if b["fits"]] != [binding]
            or review_state(row, directory) != "accept-reference"):
        raise ValueError("Requires an unprotected, reviewed reference and a compatible missing field binding")
    path = (Path(report["folder"]) / row["path"]).resolve()
    scratchpad = Path(report["scratchpads"]) / binding["slot"]
    entry, palette = map(int, row["target"].removeprefix("fldchr").split("_"))
    raw = path.read_bytes()
    sp = scratchpad.read_bytes()
    if digest(raw) != row["sha256"] or digest(sp) != binding["sha256"]:
        raise ValueError("Reference or scratchpad changed")
    fields = (zlib.crc32(sp), entry, palette, binding["record"], zlib.crc32(raw))
    link = directory / "trainman" / f"{fields[0]}-{entry}-{palette}-{binding['record']}.ftref"
    link.parent.mkdir(parents=True, exist_ok=True)
    with link.open("x", encoding="utf-8", newline="\n") as out:
        out.write("FTREF1 reviewed " + " ".join(map(str, fields)) + "\n" + str(path) + "\n")
    return link
