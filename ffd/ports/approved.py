"""The reviewed Mobile-to-Android conversions shared by Maps and Ports."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path
from uuid import uuid4

from .model import PortSet, effective_options, load_portset, target_stem
from .session import slot_label
from ..tilesets.matching import chapter_key, source_chapter


CATALOG = Path(__file__).resolve().parents[2] / "data" / "approved_ports.json"
REVIEW_CATALOG = CATALOG.with_name("tileset_review_candidates.json")

# These bundled recipes and saved builds predate the current review. Leave
# their Android sheets in place until their replacements enter the catalog.
OLDER_TILESETS = {
    (2, 0), (2, 1), (2, 2), (5, 0), (5, 2), (7, 0), (9, 0), (9, 1), (9, 2),
    (12, 0), (13, 0), (13, 1), (13, 2), (14, 1), (17, 0), (18, 0), (27, 0),
    (35, 0), (36, 0), (42, 0), (43, 0), (44, 0), (44, 2), (45, 0), (46, 0),
    (55, 0), (79, 0),
}


@lru_cache(maxsize=1)
def approved_catalog():
    portset = load_portset(CATALOG)
    for item in portset.items:
        value = item.options.get("spec")
        if value and "/" in value:
            item.options["spec"] = str(CATALOG.parent / value)
    return portset


@lru_cache(maxsize=1)
def pending_tileset_references():
    """Limit pending-review decisions to the Android textures actually audited."""
    if not REVIEW_CATALOG.is_file():
        return {}
    references = {}
    for item in load_portset(REVIEW_CATALOG).items:
        layout = Path(item.options["tileset_layout"])
        spec = json.loads(layout.read_text(encoding="utf-8"))
        references[tuple(spec["target"])] = spec["android_sha256"]
    return references


def bind_source(item, sources, context):
    """Resolve a catalog source by scratchpad identity as well as slot label."""
    item = deepcopy(item)
    if item.source.get("derive") == "android":
        ramp = item.source.get("ramp")
        if ramp:
            ramp_item = deepcopy(item)
            ramp_item.source = dict(ramp)
            item.source["ramp"] = dict(ramp, slot=bind_source(ramp_item, sources, context).source["slot"])
        return item
    expected = item.source["slot"]
    paths = context.get("sp_paths", {})
    aliases = {chapter_key(expected).casefold(), chapter_key(slot_label(expected)).casefold()}
    slots = [s for s in sources.slots
             if source_chapter(paths, s).casefold() == expected.casefold()
             or (expected == slot_label(expected) and s == expected
                 and slot_label(source_chapter(paths, s)) == expected)
             or (not paths.get(s) and chapter_key(s).casefold() in aliases)]
    if not slots:
        raise LookupError(f"Load the {expected} Mobile source.")
    item.source["slot"] = slot_label(expected) if slot_label(expected) in slots else slots[0]
    return item


def _outputs(item, converted=()):
    if item.target.get("mode", "replace") != "replace":
        return set()
    if item.kind == "weapons":
        return {"weapons"}
    if item.kind == "battle_ui":
        return {"battle_ui", "sysimg0_0", "sysimg1_0", "sysanm"}
    if item.kind == "effect":
        return set()
    stem = target_stem(item)
    stems = {convert.stem for convert in converted}
    if stem:
        stems.add(stem)
    return stems


@dataclass
class ApprovedImport:
    added: list = field(default_factory=list)
    conflicts: dict = field(default_factory=dict)
    unavailable: dict = field(default_factory=dict)
    enabled: list = field(default_factory=list)
    present: int = 0


def import_approved(current, sources, base, context):
    """Plan an idempotent import, protecting existing enabled conversions."""
    from .convert import convert_item
    from .build import plan
    result = ApprovedImport()
    indexed = defaultdict(list)
    active = set()
    for item in current:
        outputs = _outputs(item)
        if item.enabled:
            if item.kind == "character" and effective_options(item)["menu_sheet"] and outputs:
                try:
                    preview = convert_item(item, sources, base, context, encode_files=False)
                    outputs = _outputs(item, preview.extra)
                except Exception:
                    # An unavailable explicit companion cannot overwrite a catalog output.
                    pass
            active.update(outputs)
        indexed[target_stem(item) or item.kind].append(item)

    targets = base.stems()
    existing_ids = {item.id for item in current}
    for default in approved_catalog().items:
        key = target_stem(default) or default.kind
        try:
            item = bind_source(default, sources, context)
            same = max((i for i in indexed[key] if i.kind == item.kind and i.target == item.target
                        and i.source == item.source and effective_options(i) == effective_options(item)),
                       key=lambda i: i.enabled, default=None)
            if same is not None and same.enabled:
                result.present += 1
                continue
            if item.kind in ("weapons", "battle_ui"):
                batch = plan(PortSet(items=[item]), sources, base, context, strict=True)
                if batch.errors:
                    raise ValueError(batch.errors[0])
                if not batch.raw:
                    raise LookupError("The approved preset produced no output.")
                outputs = _outputs(item) | {Path(name).stem for name in batch.raw}
            else:
                if key not in targets:
                    raise LookupError("This target is missing from the Android base.")
                preview = convert_item(item, sources, base, context, encode_files=False)
                outputs = _outputs(item, preview.extra)
                if item.kind == "character" and item.options.get("menu_sheet") and not preview.extra:
                    raise LookupError("The approved menu companion could not be converted.")
                if missing := outputs - targets:
                    raise LookupError("Missing Android target " + ", ".join(sorted(missing)))
        except Exception as exc:
            result.unavailable[key] = str(exc)
            continue
        if overlaps := outputs & active:
            result.conflicts[key] = ", ".join(sorted(overlaps))
            if same is not None:
                continue
            item.enabled = False
        else:
            active.update(outputs)
            if same is not None:
                result.enabled.append(same)
                continue
        if item.id in existing_ids:
            item.id = uuid4().hex[:8]
        existing_ids.add(item.id)
        result.added.append(item)
    return result
