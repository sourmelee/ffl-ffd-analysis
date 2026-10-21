"""Read-only context for fuzzy review candidates, never correspondence decisions.

An existing Android family binding is supporting context, not tile identity.
Saved builds retain their original records and transformations verbatim. Nothing
in this module changes mappings, merges families, or grades reconstructed pixels
as genuine Mobile material.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json

from .model import Corpus, TileOccurrence


def _ordered_unique(records):
    """Stable JSON ordering also removes duplicate evidence from grouped cells."""
    return [record for _, record in sorted({
        json.dumps(record, sort_keys=True, ensure_ascii=False): record
        for record in records}.items())]


def _platform(sheets):
    values = {sheet.platform for sheet in sheets}
    return next(iter(values)) if len(values) == 1 else "mixed" if values else None


def _binding(sheet):
    mapping = sheet.metadata.get("android_mapping", {})
    return mapping if isinstance(mapping, dict) else {}


def _bound(mapping):
    return (mapping.get("mc_id") is not None
            and mapping.get("source") != "numeric_fallback"
            and (mapping.get("manual_confirmed") or mapping.get("source") is not None))


def _source_coordinate(raw):
    values = raw.get("mobile_col"), raw.get("mobile_row")
    return values if all(type(value) is int and value >= 0 for value in values) else None


class Evidence:
    """Cache sheet-level context while assessing grouped fuzzy candidates.

    Grouping repeated cell occurrences must not make repeated grass, duplicated
    palette sheets, or numeric IDs into independent witnesses. Shared drawings
    are counted once per exact fingerprint within a single cross-chapter sheet
    pair, and the largest pair count is reported rather than summing duplicates.
    """

    def __init__(self, corpus: Corpus):
        self.corpus = corpus
        self.sheets = {sheet.id: sheet for sheet in corpus.sheets}
        self.tiles = defaultdict(dict)
        self.exact_drawings = defaultdict(set)
        for tile in corpus.tiles:
            self.tiles[tile.sheet_id][tile.column, tile.row] = tile
            if tile.informative and not tile.transparent:
                self.exact_drawings[tile.sheet_id].add(tile.exact)
        self._pairs = {}
        self._builds = {}

    def _pair(self, source, destination):
        key = source.id, destination.id
        if key in self._pairs:
            return self._pairs[key]
        ma, mb = _binding(source), _binding(destination)
        support, conflicts, shared = set(), [], 0
        if source.platform == destination.platform == "mobile":
            if source.chapter != destination.chapter:
                shared = len(self.exact_drawings[source.id]
                             & self.exact_drawings[destination.id])
                if shared >= 4:
                    support.add("sheet_subset")
            if (ma.get("manual_confirmed") and mb.get("manual_confirmed")
                    and ma.get("mc_id") is not None and mb.get("mc_id") is not None
                    and ma["mc_id"] != mb["mc_id"]):
                conflicts.append({"kind": "manual_family_conflict",
                    "source_sheet": source.id, "destination_sheet": destination.id,
                    "source_manual_mc_id": ma["mc_id"],
                    "destination_manual_mc_id": mb["mc_id"]})
            elif _bound(ma) and _bound(mb) and ma["mc_id"] == mb["mc_id"]:
                support.add("manual_override" if ma.get("manual_confirmed")
                            and mb.get("manual_confirmed") else "existing_statistical_match")
        elif source.platform == "mobile" and destination.platform == "android":
            if ma.get("manual_confirmed") and ma.get("mc_id") is not None:
                if ma["mc_id"] != destination.mc_id:
                    conflicts.append({"kind": "manual_family_conflict",
                        "source_sheet": source.id, "destination_sheet": destination.id,
                        "source_manual_mc_id": ma["mc_id"],
                        "destination_mc_id": destination.mc_id})
                elif ma.get("variant") != destination.variant:
                    conflicts.append({"kind": "manual_variant_disagreement",
                        "source_sheet": source.id, "destination_sheet": destination.id,
                        "source_manual_variant": ma.get("variant"),
                        "destination_variant": destination.variant,
                        "mc_id": destination.mc_id})
                else:
                    support.add("manual_override")
            elif _bound(ma) and ma["mc_id"] == destination.mc_id:
                support.add("existing_statistical_match")
        result = {"support_types": sorted(support), "conflicts": conflicts,
                  "shared_exact_drawing_support": shared}
        self._pairs[key] = result
        return result

    def _build(self, source, destination):
        """Resolve only the same chapter/entry and an existing MC binding."""
        key = source.id, destination.id
        if key in self._builds:
            return self._builds[key]
        mapping = _binding(source)
        build = None
        if (source.platform == "mobile" and destination.platform == "android"
                and _bound(mapping) and mapping["mc_id"] == destination.mc_id):
            builds = self.corpus.manual_evidence.get("custom_palettes.json", {}).get("builds", {})
            chapter = builds.get(source.chapter) or builds.get((source.chapter or "").replace(" ", ""))
            if not chapter and isinstance(mapping.get("lookup_chapter"), str):
                label = mapping["lookup_chapter"]
                chapter = builds.get(label) or builds.get(label.replace(" ", ""))
            entry = (chapter or {}).get(str(source.entry), {})
            candidate = entry.get(str(destination.variant))
            if isinstance(candidate, dict):
                build = candidate
        self._builds[key] = build
        return build

    def assess(self, source_tiles: list[TileOccurrence],
               destination_tiles: list[TileOccurrence]) -> dict:
        """Return auditable context without deciding any candidate's identity.

        The caller groups source occurrences from one chapter. Destination
        occurrences may span many sheets. Remap agreement means only that the
        stored source coordinate occurs in the supplied source group; a stored
        flip is not applied or treated as an untransformed visual witness.
        """
        sources, destinations = defaultdict(dict), defaultdict(dict)
        for tile in source_tiles:
            if tile.sheet_id not in self.sheets:
                raise ValueError("Unknown source sheet: " + tile.sheet_id)
            sources[tile.sheet_id][tile.column, tile.row] = tile
        for tile in destination_tiles:
            if tile.sheet_id not in self.sheets:
                raise ValueError("Unknown destination sheet: " + tile.sheet_id)
            destinations[tile.sheet_id][tile.column, tile.row] = tile
        support, conflicts, remaps, forced = set(), [], [], set()
        shared = 0
        for sid in sorted(sources):
            source = self.sheets[sid]
            for did in sorted(destinations):
                destination = self.sheets[did]
                context = self._pair(source, destination)
                support.update(context["support_types"])
                conflicts.extend(context["conflicts"])
                shared = max(shared, context["shared_exact_drawing_support"])
                build = self._build(source, destination)
                if build is None:
                    continue
                cell_map = build.get("cell_map") or {}
                force_cells = set(build.get("force_android_cells") or [])
                for coordinate, tile in sorted(destinations[did].items()):
                    label = f"{coordinate[0]},{coordinate[1]}"
                    force_android = label in force_cells
                    if force_android:
                        forced.add(tile.id)
                    raw = cell_map.get(label)
                    if not isinstance(raw, dict):
                        continue
                    remote = any(k in raw for k in ("src_chapter", "src_cpk", "src_palette"))
                    agrees = _source_coordinate(raw) in sources[sid]
                    status = ("remote_source_not_reinterpreted" if remote else
                              "agrees_with_source_occurrence" if agrees else "disagrees")
                    remaps.append({"source_sheet": sid, "destination_tile": tile.id,
                        "status": status, "record": deepcopy(raw),
                        "binding": "exact_chapter_entry_variant_and_existing_mc_mapping",
                        "pixel_transform_assessed": False})
                    if agrees and not remote and not raw.get("flip_h") and not force_android:
                        support.add("manual_cell_remap")
        return {"manual_conflict": bool(conflicts) or any(r["status"] == "disagrees" for r in remaps),
            "support_types": sorted(support),
            "manual_family_conflicts": _ordered_unique(conflicts),
            "saved_remaps": _ordered_unique(remaps), "force_android_cells": sorted(forced),
            "shared_exact_drawing_support": shared,
            "source_platform": _platform(self.sheets[s] for s in sources),
            "destination_platform": _platform(self.sheets[s] for s in destinations)}


def manual_seeds(corpus: Corpus) -> list[dict]:
    """Expose scoped saved cell remaps for matcher validation, without remapping.

    Only native source palettes whose *current* variant binding matches the saved
    build are assessed. Remote sources and flips remain explicitly unassessed;
    forced Android cells cannot become native Mobile witnesses.
    """
    evidence = Evidence(corpus)
    android = defaultdict(list)
    for sheet in corpus.sheets:
        if sheet.platform == "android":
            android[sheet.mc_id, sheet.variant].append(sheet)
    seeds = []
    for source in sorted(corpus.sheets, key=lambda sheet: sheet.id):
        if source.platform != "mobile":
            continue
        mapping = _binding(source)
        if not _bound(mapping):
            continue
        for destination in sorted(android.get((mapping["mc_id"], mapping.get("variant")), []),
                                  key=lambda sheet: sheet.id):
            build = evidence._build(source, destination)
            if build is None:
                continue
            cell_map = build.get("cell_map") or {}
            forced = set(build.get("force_android_cells") or [])
            for coordinate, tile in sorted(evidence.tiles[destination.id].items()):
                label = f"{coordinate[0]},{coordinate[1]}"
                raw = cell_map.get(label)
                if not isinstance(raw, dict) and label not in forced:
                    continue
                raw = raw if isinstance(raw, dict) else None
                remote = raw is not None and any(k in raw for k in
                    ("src_chapter", "src_cpk", "src_palette"))
                native = (evidence.tiles[source.id].get(_source_coordinate(raw))
                          if raw is not None and not remote else None)
                status = ("FORCE_ANDROID" if label in forced else
                          "UNASSESSED_REMOTE_SOURCE" if remote else
                          "UNASSESSED_FLIP" if raw.get("flip_h") else
                          "ASSESSABLE" if native is not None else "UNAVAILABLE_SOURCE")
                seeds.append({"source_sheet": source.id,
                    "source_occurrences": [native.id] if native is not None else [],
                    "destination_occurrence": tile.id, "record": deepcopy(raw), "status": status})
    return _ordered_unique(seeds)
