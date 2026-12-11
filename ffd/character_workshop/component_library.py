"""Persistent, source-scoped canonical components and append-only decisions."""
from collections import Counter, defaultdict
from pathlib import Path

from .core import digest, fingerprints, identity
from .inventory import decode_member, load_source
from .mask_review import previews, write_review
from .review_queue import read_decisions
from .semantic import ANNOTATIONS

LIBRARY_SCHEMA = "fforacle.character_workshop.components/1"
DECISION_SCHEMA = "fforacle.character_workshop.component_decision/1"
DECISIONS = ("accept", "reject", "needs_changes", "pending")


def build_library(proposals, stats=(), warnings=()):
    bank = {}
    references, seen_objects = {}, {}

    def intern(ref):
        object_id = id(ref)
        if object_id not in seen_objects:
            key = identity(ref)
            references[key] = ref
            seen_objects[object_id] = (key, ref)
        return seen_objects[object_id][0]

    for row in proposals:
        ref = row["reference"]
        ref_id = intern(ref)
        provenance = ref["source"]
        owner = ref["member_id"] if row["role"] == "identity" else ref["job_id"]
        family = {"platform": provenance["platform"], "source_sha256": provenance["source_sha256"],
                  "role": row["role"], "owner": owner, "cut": ref["cut"], "method": row["method"]}
        key = {"family": identity(family), "pose": ref["pose"], "native_size": row["native_size"],
               "bounds": row["mask"]["bounds"], "pixels": row["fingerprints"]["exact"]}
        component_id = identity(key)
        if component_id not in bank:
            bank[component_id] = {"id": component_id, "family": family, "family_id": key["family"],
                                  "classification": "experimental", "subtype": row["subtype"],
                                  "pose": ref["pose"], "native_size": row["native_size"],
                                  "mask": row["mask"], "fingerprints": row["fingerprints"],
                                  "occurrences": {}}
        bank[component_id]["occurrences"][ref_id] = {
            "reference": ref_id, "support": sorted({intern(other) for other in row["support"]}),
            "contrast": sorted({intern(other) for other in row["contrast"]}),
            "pixel_origin": row["pixel_origin"],
        }
    components = []
    for key in sorted(bank):
        entry = bank[key]
        occurrences = entry["occurrences"]
        entry["occurrences"] = [occurrences[i] for i in sorted(occurrences)]
        components.append(entry)
    return {"schema": LIBRARY_SCHEMA, "components": components,
            "references": dict(sorted(references.items())), "sources": list(stats),
            "warnings": list(warnings), "counts": dict(Counter(c["family"]["role"] for c in components))}


def component_binding(component):
    """Unrelated census or library additions are outside a review binding."""
    return identity(component)


def source_frame(component, references, occurrence=0, read_source=load_source):
    reference_id = component["occurrences"][occurrence]["reference"]
    ref = references[reference_id]
    if identity(ref) != reference_id:
        raise ValueError("Component source reference has changed")
    prov = ref["source"]
    files, current, _ = read_source(Path(prov["source"]), prov["platform"])
    if current != prov["source_sha256"]:
        raise ValueError("Component source changed")
    blob = files[prov["member"]]
    if digest(blob) != prov["member_sha256"]:
        raise ValueError("Component member changed")
    for name, binding in ref["layout_member_sha256"].items():
        if digest(files[name]) != binding:
            raise ValueError(f"Component layout evidence changed: {name}")
    sheet = decode_member(blob, prov)
    frame = {"frame_rect": ref["frame_rect"], "mask_runs": component["mask"]["mask_runs"]}
    original, overlay, isolated = previews(sheet, frame)
    if (fingerprints(original)["exact"] != ref["frame_sha256"]
            or fingerprints(isolated.crop(tuple(component["mask"]["bounds"]))) != component["fingerprints"]):
        raise ValueError("Component is stale or no longer matches the source frame")
    return original, overlay, isolated


class ComponentLibrary:
    def __init__(self, report, path, decisions):
        if report.get("schema") != LIBRARY_SCHEMA:
            raise ValueError("Choose a Character Workshop component library")
        self.report, self.path, self.decisions = report, Path(path), Path(decisions)
        self.references = report["references"]
        self.components = {row["id"]: row for row in report["components"]}
        if len(self.components) != len(report["components"]):
            raise ValueError("Duplicate component identity")
        self.bindings = {key: component_binding(row) for key, row in self.components.items()}
        verified = {key for key, value in self.references.items() if identity(value) == key}
        self.invalid_components = {
            key for key, component in self.components.items()
            if any(ref not in verified for occurrence in component["occurrences"]
                   for ref in (occurrence["reference"], *occurrence["support"], *occurrence["contrast"]))
        }
        self.reload()

    def reload(self):
        events, file_errors = read_decisions(self.decisions)
        self.file_errors = file_errors
        self.history = defaultdict(dict)
        self.heads = defaultdict(set)
        self.ignored = 0
        for event in events:
            if not isinstance(event, dict) or event.get("schema") != DECISION_SCHEMA:
                self.ignored += 1
                continue
            body = {key: value for key, value in event.items() if key != "id"}
            key = body.get("component")
            try:
                valid = (key in self.components and key not in self.invalid_components
                         and event.get("id") == identity(body)
                         and body.get("component_sha256") == self.bindings[key]
                         and body.get("decision") in DECISIONS
                         and body.get("subtype") in ANNOTATIONS.get(body.get("role"), ())
                         and isinstance(body.get("previous"), list)
                         and len(set(body["previous"])) == len(body["previous"])
                         and all(isinstance(predecessor, str) for predecessor in body["previous"])
                         and all(isinstance(body.get(field), str) and body[field].strip()
                                 for field in ("name", "reviewer", "note")))
            except TypeError:
                valid = False
            if valid:
                self.history[key][event["id"]] = event
            else:
                self.ignored += 1
        for key, timeline in self.history.items():
            resolved = {}
            remaining = dict(timeline)
            while remaining:
                ready = {i: event for i, event in remaining.items()
                         if all(p in resolved for p in event["previous"])}
                if not ready:
                    self.ignored += len(remaining)
                    break
                resolved.update(ready)
                for i in ready:
                    del remaining[i]
            self.history[key] = resolved
            self.heads[key] = set(resolved) - {parent for event in resolved.values() for parent in event["previous"]}

    def current(self, key):
        heads = self.heads[key]
        return self.history[key][next(iter(heads))] if len(heads) == 1 else None

    def status(self, key):
        if len(self.heads[key]) > 1:
            return "conflict"
        event = self.current(key)
        return event["decision"] if event else "pending"

    def search(self, query="", *, role=None, status=None):
        needle = query.casefold()
        for key, row in self.components.items():
            event = self.current(key) or {}
            actual_role = event.get("role", row["family"]["role"])
            if (role and actual_role != role) or (status and self.status(key) != status):
                continue
            owner = "member" if row["family"]["role"] == "identity" else "job"
            label = event.get("name", f"{actual_role} · {row['family']['platform']} · "
                              f"{owner} {row['family']['owner']} · sprite {row['pose'][-1]} · {key[:10]}")
            if needle in (f"{label} {key} {actual_role} {row['family']['platform']} "
                          f"{row['family']['owner']} {event.get('tags', [])}").casefold():
                yield row, label, self.status(key)

    def save(self, key, decision, *, name, role, subtype, reviewer, note, tags=(), previous=()):
        self.reload()
        if key in self.invalid_components:
            raise ValueError("Component comparison evidence changed")
        if decision not in DECISIONS or subtype not in ANNOTATIONS.get(role, ()):
            raise ValueError("Choose a decision and valid semantic role/subtype")
        if not (name.strip() and reviewer.strip() and note.strip()):
            raise ValueError("Name, reviewer and rationale are required")
        if set(previous) != self.heads[key]:
            raise ValueError("Review history changed. Reload and explicitly select the current decisions.")
        if decision == "accept":
            component = self.components[key]
            source_frame(component, self.references)
        body = {"schema": DECISION_SCHEMA, "component": key, "component_sha256": self.bindings[key],
                "decision": decision, "previous": sorted(previous), "name": name.strip(),
                "role": role, "subtype": subtype, "tags": sorted({tag.strip() for tag in tags if tag.strip()}),
                "reviewer": reviewer.strip(), "note": note.strip(), "promotes_recipe": False}
        event = {"id": identity(body), **body}
        write_review(self.decisions / f"{event['id']}.json", self.path, self.report, event, create_parent=True)
        self.reload()
        return event
