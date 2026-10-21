"""Read-only workbench adapter for the existing genealogy CLI and reports.

This module has no Tk dependency and never loads retail assets or writes files.
Run planning reuses the CLI's output guards; a caller starts the returned argv
without a shell. The report browser keeps original records by reference, indexes
only bounded search text, and serializes full evidence only when requested.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from . import SCHEMA_VERSION
from .reporting import json_text, markdown_summary


MODES = (
    ("inventory", "Inventory"),
    ("analyze", "Families and palettes"),
    ("leave-one-out", "Leave one chapter out"),
    ("map-context", "Map correspondence"),
    ("fuzzy", "Fuzzy tile review"),
    ("assess-context", "Independent map assessment"),
)


@dataclass(frozen=True)
class RunRequest:
    mode: str
    scratchpads: tuple[tuple[str | None, str], ...] = ()
    sp_dir: str = ""
    android: str = ""
    output_dir: str = ""
    fuzzy_report: str = ""
    map_pairs: str = ""
    chapter: str = ""
    review: bool = True
    mobile_only: bool = False
    exact_only: bool = False
    review_limit: int = 8


@dataclass(frozen=True)
class RunPlan:
    command: list[str]
    report_path: Path
    summary_path: Path
    review_dir: Path | None
    output_dir: Path


def _file(value: str, label: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"{label} does not exist or is not a file: {path}")
    return path


def plan_run(request: RunRequest) -> RunPlan:
    """Validate a request and reserve fresh *names*, without creating anything.

    Source files, supplied folders, mapping evidence, code and documentation are
    protected. Names are unique per launch, and the unchanged CLI checks again
    immediately before writing. Cache content is disposable derived data only.
    """
    # Reuse the command's guards rather than maintaining a second safety policy.
    from tools.tileset_genealogy import ROOT, _new_output
    from ..tools_view.settings import python_exe

    if request.mode not in dict(MODES):
        raise ValueError(f"Unknown genealogy mode: {request.mode}")
    if type(request.review_limit) is not int or request.review_limit < 0:
        raise ValueError("Review limit must be a nonnegative whole number")
    if not request.output_dir.strip():
        raise ValueError("Choose an output folder for the new reports")

    sources: list[Path] = [ROOT / "data"]
    source_args: list[str] = []
    mobile_sources = False
    if request.sp_dir:
        directory = Path(request.sp_dir).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError(f"Scratchpad folder does not exist: {directory}")
        mobile_sources = any(directory.glob("*.sp"))
        sources.append(directory)
        source_args.extend(("--sp-dir", str(directory)))
    for slot, raw_path in request.scratchpads:
        path = _file(raw_path, "Scratchpad")
        if slot is not None and (not str(slot).strip() or "=" in str(slot)):
            raise ValueError("An explicit slot must be nonempty and cannot contain '='")
        if slot is None and "=" in str(path):
            raise ValueError("A scratchpad path containing '=' needs an explicit slot label")
        sources.append(path)
        mobile_sources = True
        source_args.extend(("--sp", f"{slot}={path}" if slot is not None else str(path)))
    if request.android:
        android = Path(request.android).expanduser().resolve()
        if not android.is_file() and not android.is_dir():
            raise ValueError(f"Android collection does not exist: {android}")
        sources.append(android)
        source_args.extend(("--obb", str(android)))
    if not mobile_sources and not request.android:
        raise ValueError("Choose at least one scratchpad or Android collection")
    if request.mode == "leave-one-out" and not mobile_sources:
        raise ValueError("Leave-one-out needs at least one Mobile scratchpad")

    extra_args: list[str] = []
    prior_reports: set[Path] = set()
    if request.mode in ("map-context", "assess-context") and request.map_pairs:
        pairs = _file(request.map_pairs, "Map-pair manifest")
        sources.append(pairs)
        prior_reports.add(pairs)
        extra_args.extend(("--map-pairs", str(pairs)))
    if request.mode == "assess-context":
        if not request.fuzzy_report:
            raise ValueError("Independent map assessment requires a saved fuzzy report")
        saved = _file(request.fuzzy_report, "Saved fuzzy report")
        sources.append(saved)
        prior_reports.add(saved)
        extra_args.extend(("--fuzzy-report", str(saved)))
    if request.mode == "leave-one-out" and request.chapter.strip():
        extra_args.extend(("--chapter", request.chapter.strip()))
    if request.mode in ("leave-one-out", "fuzzy") and request.mobile_only:
        extra_args.append("--mobile-only")
    if request.mode in ("inventory", "analyze") and request.exact_only:
        extra_args.append("--exact-only")

    output = Path(request.output_dir).expanduser().resolve()
    if output.exists() and not output.is_dir():
        raise ValueError(f"Output folder is not a directory: {output}")
    protected = [ROOT / name for name in ("data", "ffd", "tests", "tools", "docs", ".git")]
    for source in sources + protected:
        source = source.resolve()
        if output == source or (output in source.parents and source not in prior_reports):
            raise ValueError(f"Output folder contains source or evidence: {source}")
    token = f"genealogy-{request.mode}-{uuid4().hex}"
    report = _new_output(output / f"{token}.json", sources)
    summary = _new_output(output / f"{token}.md", sources)
    review = (_new_output(output / f"{token}-review", sources, directory=True)
              if request.review and request.mode != "leave-one-out" else None)
    # A hypothetical new child checks an existing cache directory's resolved
    # location too, including symlinks, without making or clearing that child.
    cache = output / "fingerprint-cache"
    if cache.exists() and not cache.is_dir():
        raise ValueError(f"Fingerprint cache is not a directory: {cache}")
    resolved_cache = cache.resolve()
    if any(resolved_cache == source.resolve() or resolved_cache in source.resolve().parents
           for source in sources + protected):
        raise ValueError("Fingerprint cache contains source or evidence")
    _new_output(cache / token, sources, directory=True)
    command = [python_exe(), "-u", str(ROOT / "tools" / "tileset_genealogy.py"),
               request.mode, *source_args, "--data-dir", str(ROOT / "data"),
               "--out", str(report), "--summary", str(summary),
               "--cache-dir", str(cache), *extra_args]
    if review is not None:
        command.extend(("--review-dir", str(review), "--review-limit", str(request.review_limit)))
    return RunPlan(command, report, summary, review, output)


@dataclass(frozen=True)
class Row:
    key: str
    label: str
    status: str
    detail: dict[str, Any]


_SECTIONS = (
    ("Families", "canonical_families"),
    ("Tiles", "canonical_tiles"),
    ("Tile occurrences", "tile_occurrences"),
    ("Inventory", "tileset_occurrences"),
    ("Chapters", "chapter_inventory"),
    ("Edges", "edges"),
    ("Android family links", "android_family_links"),
    ("Palette relations", "palette_relationships"),
    ("Geometry groups", "canonical_geometries"),
    ("Native palettes", "native_palette_groups"),
    ("Palette reorderings", "native_palette_reorderings"),
    ("Custom palette comparisons", "custom_palette_native_comparisons"),
    ("Fuzzy candidates", "fuzzy_candidates"),
    ("Unresolved queries", "unresolved_queries"),
    ("Artwork classes", "artwork_classes"),
    ("Manual seed validation", "manual_seed_validation"),
    ("Context assessments", "candidate_assessments"),
    ("Map context", "map_context_evidence"),
    ("Map inventory", "map_inventory"),
    ("Map headers", "maps"),
    ("Map pair candidates", "map_pair_candidates"),
    ("Map pairs", "map_pairs"),
    ("Confirmed map pairs", "confirmed_map_pairs"),
    ("Map review proposals", "map_review_proposals"),
    ("Map pair diagnostics", "map_pair_diagnostics"),
    ("Occurrence observations", "occurrence_observations"),
    ("Disagreements", "disagreements"),
    ("Sources", "sources"),
    ("Warnings", "warnings"),
)


_MOBILE_LOCATION = re.compile(r"mobile/([^/]+)/cpk/(\d+)/entry/(\d+)/palette/(\d+)(?:/cell/(\d+))?\Z")
_ANDROID_LOCATION = re.compile(r"android/mc/(\d+)/variant/(\d+)(?:/cell/(\d+))?\Z")


def _friendly_location(value: str) -> str:
    mobile = _MOBILE_LOCATION.fullmatch(value)
    if mobile:
        chapter, pack, entry, palette, cell = mobile.groups()
        label = f"{chapter} · CPK{pack} entry{entry} · palette{palette}"
        if cell is not None:
            label += f" cell{cell}"
        return label[:180]
    android = _ANDROID_LOCATION.fullmatch(value)
    if android:
        mc, variant, cell = android.groups()
        label = f"Android mc{mc} · variant{variant}"
        if cell is not None:
            label += f" cell{cell}"
        return label
    return value[:180]


def _occurrence_label(occurrences: list) -> str:
    label = _friendly_location(str(occurrences[0]))
    if len(occurrences) > 1:
        count = len(occurrences) - 1
        label += f" (+{count} alternative{'s' if count != 1 else ''})"
    return label


def _label(record: dict, index: int, query_sources: dict | None = None) -> str:
    sources = record.get("source_occurrences")
    if not sources and query_sources is not None:
        sources = query_sources.get(record.get("source_query"))
    destinations = record.get("destination_occurrences")
    if isinstance(sources, list) and sources:
        label = _occurrence_label(sources)
        if isinstance(destinations, list) and destinations:
            label += " → " + _occurrence_label(destinations)
        return label
    if (isinstance(record.get("source"), (str, int))
            and isinstance(record.get("destination"), (str, int))):
        return (_friendly_location(str(record["source"])) + " → "
                + _friendly_location(str(record["destination"])))
    identifier = record.get("id")
    if isinstance(identifier, str) and identifier.startswith("tile/") and isinstance(record.get("occurrences"), list):
        count = len(record["occurrences"])
        return f"Tile {identifier[5:17]} · {count} occurrence{'s' if count != 1 else ''}"
    for key in ("id", "candidate", "target_chapter", "chapter", "path", "name"):
        value = record.get(key)
        if isinstance(value, (str, int)):
            if key == "id" and record.get("target_chapter") is not None:
                return f"{value} · {record['target_chapter']}"
            return _friendly_location(str(value)) if key == "id" else str(value)
    for key in ("source_query", "source", "sheet", "map_pair", "key", "kind", "message"):
        value = record.get(key)
        if isinstance(value, (str, int)):
            return str(value)
    return f"Record {index + 1}"


def _status(record: dict) -> str:
    parts = []
    for key in ("status", "assessment", "visual_assessment", "relation", "method", "confidence",
                "occurrence_identity", "provenance", "provenance_if_used", "grade"):
        value = record.get(key)
        if isinstance(value, (str, int, float)) and str(value) not in parts:
            parts.append(str(value))
    if record.get("ambiguous") is True or record.get("ambiguous_rank") is True:
        if "AMBIGUOUS" not in parts:
            parts.append("AMBIGUOUS")
    if record.get("requires_review") is True:
        parts.append("review required")
    manual = record.get("manual_assessment")
    if isinstance(manual, dict) and manual.get("manual_conflict") is True:
        parts.append("manual answer retained")
    return " · ".join(parts)


def _search_text(row: Row, limit: int = 8192) -> str:
    """Bounded compact index; full nested evidence stays in ``row.detail``.

    Scalar fields and preservation/evidence metadata precede sampled deep
    alternatives. A fold with thousands of donor groups cannot duplicate its
    entire JSON representation in the search cache.
    """
    parts = [row.key, row.label, row.status]
    remaining = max(0, limit - sum(map(len, parts)))

    def visit(value, depth=0):
        nonlocal remaining
        if remaining <= 0 or depth > 4:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                visit(key, depth + 1)
                visit(item, depth + 1)
                if remaining <= 0:
                    break
        elif isinstance(value, (list, tuple)):
            for item in value[:24]:
                visit(item, depth + 1)
                if remaining <= 0:
                    break
        elif value is not None:
            text = str(value)[:remaining]
            parts.append(text)
            remaining -= len(text) + 1

    # Search scalar identifiers even if an earlier huge donor list fills up.
    for key, value in row.detail.items():
        if not isinstance(value, (list, dict)):
            visit(key)
            visit(value)
    for key in ("provenance", "provenance_if_used", "manual_assessment", "evidence_types",
                "evidence", "exclusion", "policy", "metadata"):
        if key in row.detail:
            visit(row.detail[key])
    visit(row.detail)
    return " ".join(parts).casefold()


def _row_key(section: str, index: int, record: dict) -> str:
    return f"{section}/{index}/{record.get('id', '')}"


def _row(section: str, index: int, record: dict, query_sources: dict | None = None) -> Row:
    return Row(_row_key(section, index, record), _label(record, index, query_sources), _status(record), record)


class ReportDocument:
    """A validated saved report with lazy, bounded-cost browser rows.

    The original report and every record's complete evidence are retained. Text
    search indexes compact identifiers, provenance, evidence and sampled nested
    references; it is intentionally not a second serialized copy of the graph.
    """

    def __init__(self, report: dict, path: Path | None = None):
        if not isinstance(report, dict):
            raise ValueError("A genealogy report must be a JSON object")
        version = report.get("schema_version")
        if type(version) is not int or not 1 <= version <= SCHEMA_VERSION:
            raise ValueError(f"Unsupported genealogy schema: {version!r}")
        if report.get("mode") not in dict(MODES):
            raise ValueError(f"Unknown genealogy report mode: {report.get('mode')!r}")
        if not isinstance(report.get("summary"), dict):
            raise ValueError("Genealogy report has no summary object")
        self.report = report
        self.path = path
        self.sections: dict[str, list[dict]] = {}
        for label, key in _SECTIONS:
            if key in report:
                records = report[key]
                if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
                    raise ValueError(f"Genealogy section '{key}' must be an array of objects")
                if records:
                    self.sections[label] = records
        if "edges" in report:
            sheets = [edge for edge in report["edges"] if "matches" in edge]
            if sheets:
                self.sections["Sheet relations"] = sheets
        folds = report.get("leave_one_out", {})
        if not isinstance(folds, dict):
            raise ValueError("Genealogy leave_one_out must be an object")
        results = folds.get("results", [])
        if not isinstance(results, list) or any(not isinstance(row, dict) for row in results):
            raise ValueError("Genealogy leave_one_out results must be an array of objects")
        if results:
            self.sections["Leave-one-out"] = results
            # Shallow wrappers add fold context while preserving nested donor
            # references; only the small record dictionaries are duplicated.
            for label, key in (("Held-out tiles", "tiles"), ("Held-out palettes", "palettes")):
                children = []
                for fold in results:
                    values = fold.get(key, [])
                    if not isinstance(values, list) or any(not isinstance(row, dict) for row in values):
                        raise ValueError(f"Held-out {key} must be an array of objects")
                    children.extend({"target_chapter": fold["target_chapter"], **row} for row in values)
                if children:
                    self.sections[label] = children
            donor_groups = []
            for fold in results:
                groups = fold.get("donor_groups", {})
                if not isinstance(groups, dict) or any(not isinstance(group, dict)
                                                       for group in groups.values()):
                    raise ValueError("Held-out donor_groups must map group identifiers to objects")
                donor_groups.extend({"id": identifier, "target_chapter": fold["target_chapter"], **group}
                                    for identifier, group in groups.items())
            if donor_groups:
                self.sections["Held-out donor groups"] = donor_groups
        evidence = report.get("existing_evidence", {})
        if not isinstance(evidence, dict):
            raise ValueError("Genealogy existing_evidence must be an object")
        if evidence:
            self.sections["Existing manual and statistical evidence"] = [
                {"source": name, "value": value} for name, value in evidence.items()]
        metadata = [
            {"key": key, "value": report[key]}
            for key in ("summary", "methods", "policy", "reconstruction_provenance", "android_projection",
                        "fuzzy_source_binding", "fuzzy_policy") if key in report]
        self.sections["Policy and provenance"] = metadata
        try:
            self.summary_text = markdown_summary(report)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(f"Malformed genealogy report summary: {exc}") from exc
        self._rows: dict[str, list[Row]] = {}
        self._search: dict[str, list[str]] = {}
        self._query_sources = {query["id"]: query["source_occurrences"]
            for query in report.get("unresolved_queries", [])
            if isinstance(query.get("id"), str) and isinstance(query.get("source_occurrences"), list)}

    @classmethod
    def load(cls, path: str | Path) -> "ReportDocument":
        path = Path(path).expanduser().resolve()
        with path.open("r", encoding="utf-8-sig") as stream:
            report = json.load(stream)
        return cls(report, path)

    def rows(self, section: str, query: str = "") -> list[Row]:
        if section not in self.sections:
            return []
        if section not in self._rows:
            self._rows[section] = [
                _row(section, index, record, self._query_sources)
                for index, record in enumerate(self.sections[section])]
        rows = self._rows[section]
        terms = query.casefold().split()
        if not terms:
            return rows
        if section not in self._search:
            self._search[section] = [_search_text(row) for row in rows]
        return [row for row, text in zip(rows, self._search[section]) if all(term in text for term in terms)]

    def find(self, reference: str, target_chapter: str | None = None) -> list[tuple[str, Row]]:
        """Find exact graph identifiers or displayed row keys without indexing.

        A held-out donor group can have the same identifier in multiple folds.
        Every matching fold is returned unless explicitly scoped to a target;
        choosing the first occurrence would erase the exclusion context.
        """
        found = []
        for section, records in self.sections.items():
            for index, record in enumerate(records):
                if (target_chapter is not None and "target_chapter" in record
                        and record["target_chapter"] != target_chapter):
                    continue
                if record.get("id") == reference or _row_key(section, index, record) == reference:
                    cached = self._rows.get(section)
                    found.append((section, cached[index] if cached is not None
                                  else _row(section, index, record, self._query_sources)))
        return found

    def detail(self, row: Row) -> str:
        return json_text(row.detail)
