"""Reviewable source references from the native character census."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

from ..constants import CHARA_TABLE
from .core import SCHEMA, identity
from .inventory import load_source
from .mask_review import frame_and_mask, load_sheet, write_review
from .review_queue import read_decisions

LOCAL = Path(__file__).resolve().parents[2] / "local"
REVIEWS = LOCAL / "character_workshop" / "source_reference_reviews"
REVIEW_SCHEMA = "fforacle.character_workshop.source_reference_review/1"
COVERAGE_SCHEMA = "fforacle.character_workshop.source_reference_coverage/1"
DECISIONS = ("accept", "reject", "needs_changes")
ROLES = {"party": "Party and guests", "npc": "NPCs", "map_actor": "Android map actors"}
NAMES = {row[0]: row[2] for row in CHARA_TABLE}
MEMBER = re.compile(r"(?:boot job (\d+), )?chara_set member (\d+)")
NPC = re.compile(r"mpk\d+\.dat map \d+ NPC \d+")
MAP_ACTOR = re.compile(r"mpk\d+_\d+\.dat map \d+ event \d+")


def _owner_role(platform, record_member, owner):
    match = MEMBER.fullmatch(owner)
    if match and int(match[2]) in NAMES:
        return "party", f"{NAMES[int(match[2])]} · {owner}"
    if platform == "mobile" and record_member == "boot_data.dat" and NPC.fullmatch(owner):
        return "npc", owner
    if platform == "android" and record_member == "field_anm.dat" and MAP_ACTOR.fullmatch(owner):
        return "map_actor", owner
    return None, None


@dataclass(frozen=True)
class Appearance:
    key: str
    role: str
    asset: dict
    owners: tuple
    frames: tuple
    masks: dict

    @property
    def platform(self):
        return self.asset["provenance"]["platform"]

    @property
    def label(self):
        prov = self.asset["provenance"]
        sheet = prov["member"]
        if self.platform == "mobile":
            sheet += f" {prov['entry']} / palette {prov['palette']}"
        return f"{Path(prov['source']).name} · {sheet}"


def _appearances(asset):
    prov = asset["provenance"]
    platform = prov["platform"]
    layout = asset["layout"]
    records = defaultdict(lambda: defaultdict(set))
    for row in layout.get("native", {}).get("records", ()):
        if row.get("binding") != "source_record" or not row["rectangles"]:
            continue
        for owner in row["owners"]:
            role, name = _owner_role(platform, row["member"], owner)
            if role:
                records[role][(row["member"], row["record"])].add(name)
    for role, refs in sorted(records.items()):
        by_frame = {}
        for frame in layout["frames"]:
            bindings = [ref for ref in frame.get("native_refs", ()) if (ref["member"], ref["record"]) in refs]
            if bindings:
                by_frame[frame["index"]] = {**frame, "native_refs": bindings}
        if not by_frame:
            continue
        owners = tuple(sorted(set().union(*refs.values())))
        frames = tuple(by_frame.values())
        masks = {mask["id"]: mask for mask in asset["candidates"]
                 if mask["frame"] in by_frame and mask["frame_rect"] == by_frame[mask["frame"]]["rect"]}
        key = identity([asset["id"], role, owners, frames])
        yield Appearance(key, role, asset, owners, frames, masks)


class ReferenceIndex:
    def __init__(self, report, path, reviews=REVIEWS):
        if report.get("schema") != SCHEMA or "layout_coverage" not in report:
            raise ValueError("Choose a Character Workshop census with native layout evidence")
        self.report, self.path, self.reviews = report, Path(path), Path(reviews)
        original = [a for a in report["assets"] if a["provenance"]["namespace"] == "original"
                    and a["provenance"]["platform"] in ("android", "mobile")]
        self.appearances = {row.key: row for asset in original for row in _appearances(asset)}
        indexed = {row.asset["id"] for row in self.appearances.values()}
        self.unclassified = dict(Counter(a["provenance"]["platform"] for a in original if a["id"] not in indexed))
        self.reload()

    def reload(self):
        events, self.file_errors = read_decisions(self.reviews)
        decisions = defaultdict(set)
        self.invalid = 0
        for event in events:
            try:
                row = self.appearances[event["appearance"]]
                expected = self._event(row, event["mask"], event["decision"], event["reviewer"], event["note"])
                if event == expected:
                    decisions[row.key, event["mask"]].add(event["decision"])
                    continue
            except (KeyError, TypeError, ValueError):
                pass
            self.invalid += 1
        self.states = {key: next(iter(values)) if len(values) == 1 else "conflict"
                       for key, values in decisions.items()}

    def state(self, row, mask):
        return self.states.get((row.key, mask), "pending")

    def _event(self, row, mask, decision, reviewer, note):
        if decision not in DECISIONS or not all(isinstance(s, str) and s.strip() for s in (reviewer, note)):
            raise ValueError("Enter a decision, reviewer and rationale")
        return {"schema": REVIEW_SCHEMA, "appearance": row.key, "mask": mask,
                "mask_sha256": identity(row.masks[mask]), "decision": decision,
                "reviewer": reviewer.strip(), "note": note.strip()}

    def save(self, key, mask, decision, reviewer, note):
        row = self.appearances[key]
        event = self._event(row, mask, decision, reviewer, note)
        self.reload()
        if self.state(row, mask) != "pending":
            raise ValueError("A decision already exists for this reference. Reload the review queue.")
        frame_and_mask(load_sheet(row.asset), row.masks[mask])
        path = self.reviews / f"reference-{identity(event)}.json"
        write_review(path, self.path, self.report, event, create_parent=True)
        self.reload()
        return path

    def search(self, query="", *, role="", platform="", state=""):
        terms = query.casefold().split()
        for row in sorted(self.appearances.values(), key=lambda item: (item.platform, item.label, item.role)):
            if (role and row.role != role) or (platform and row.platform != platform):
                continue
            if state and not any(self.state(row, key) == state for key in row.masks):
                continue
            if terms and not all(term in f"{row.label} {' '.join(row.owners)}".casefold() for term in terms):
                continue
            yield row

    def coverage(self):
        coverage = defaultdict(Counter)
        for row in self.appearances.values():
            prov = row.asset["provenance"]
            counts = coverage[row.platform, prov["source"], row.role]
            counts.update({"appearances": 1, "frames": len(row.frames), "masks": len(row.masks)})
            counts.update(self.state(row, mask) for mask in row.masks)
        sources = []
        for source in self.report["sources"]:
            if source["namespace"] != "original":
                continue
            platform, path = source["platform"], source["path"]
            try:
                _, checksum, _ = load_source(Path(path), platform)
                status = "current" if checksum == source.get("sha256") else "changed"
            except (OSError, ValueError, KeyError) as exc:
                status = f"unavailable · {exc}"
            sources.append({"platform": platform, "source": path, "source_state": status,
                            "roles": {role: dict(coverage[platform, path, role]) for role in ROLES}})
        return {"schema": COVERAGE_SCHEMA, "sources": sources, "unclassified": self.unclassified,
                "invalid_decisions": self.invalid, "review_file_errors": self.file_errors}
