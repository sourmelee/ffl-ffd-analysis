"""Conservative map identity candidates and auditable coordinate correspondence.

Coordinates never pair maps by numeric ID. Explicit confirmations or a unique
full-layout candidate with independent content witnesses are required. All output
is evidence for review, never a replacement cell map or native donor plan.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import struct

from PIL import Image

from ..field.chips import chip_to_image, chip_to_inner
from . import SCHEMA_VERSION
from .fingerprints import fingerprint
from .model import record


def layout_signature(m):
    labels, digest = {}, hashlib.sha256()
    active = []
    for number, layer in enumerate(m.layers):
        if layer is None:
            continue
        active.append(number)
        for word in layer:
            if word not in labels:
                labels[word] = len(labels)
            digest.update(struct.pack(">I", labels[word]))
    return m.width, m.height, tuple(active), digest.hexdigest()


class _Tiles:
    def __init__(self, corpus):
        self.corpus = corpus
        self.sheets = {s.id: s for s in corpus.sheets}
        self.mobile = {(s.chapter, s.entry, s.palette): s for s in corpus.sheets if s.platform == "mobile"}
        self.android = {(s.mc_id, s.variant): s for s in corpus.sheets if s.platform == "android"}
        self.tiles = {(t.sheet_id, t.cell): t for t in corpus.tiles}
        self.projected = {}
        self.manual_cache = {}

    def ref(self, m, word):
        if word is None or word < 0:
            return None
        slot, cell = chip_to_image(word), chip_to_inner(word)
        header = m.slots.get(slot)
        if header is None:
            return None
        if m.platform == "mobile":
            sheet = self.mobile.get((m.chapter, header["entry"], header["palette"]))
        else:
            # Match the engine's existing variant-0 fallback, recording the choice.
            sheet = self.android.get((header["mc_id"], header["variant"]))
            if sheet is None:
                sheet = self.android.get((header["mc_id"], 0))
        if sheet is None or (sheet.id, cell) not in self.tiles:
            return None
        known = slot in m.animation_known_slots and cell < header.get("attribute_cell_count", 256)
        return {"sheet": sheet, "tile": self.tiles[sheet.id, cell], "slot": slot,
                "word": word, "static": known and (slot, cell) not in m.animated}

    def projected_fp(self, ref):
        key = ref["tile"].id
        if key not in self.projected:
            sheet, tile = ref["sheet"], ref["tile"]
            image = self.corpus.images.get(sheet.id)
            fp = None
            if image is not None and (sheet.cell_width, sheet.cell_height) == (32, 32):
                x, y = tile.column*32, tile.row*32
                fp = fingerprint(image.crop((x, y, x+32, y+32)).resize((16, 16), Image.Resampling.NEAREST))
            self.projected[key] = fp
        return self.projected[key]

    def manual(self, source, destination):
        key = source["tile"].id, destination["tile"].id
        if key not in self.manual_cache:
            self.manual_cache[key] = self._manual(source, destination)
        return self.manual_cache[key]

    def _manual(self, source, destination):
        s, d = source["sheet"], destination["sheet"]
        mapping = s.metadata.get("android_mapping", {})
        conflict = bool(mapping.get("manual_confirmed") and mapping.get("mc_id") != d.mc_id)
        variant_disagreement = bool(mapping.get("manual_confirmed") and mapping.get("mc_id") == d.mc_id
                                    and mapping.get("variant") != d.variant)
        data = self.corpus.manual_evidence.get("custom_palettes.json", {})
        builds = data.get("builds", {})
        chapter = builds.get(s.chapter) or builds.get((s.chapter or "").replace(" ", "")) or {}
        if not chapter and mapping.get("lookup_chapter"):
            label = mapping["lookup_chapter"]
            chapter = builds.get(label) or builds.get(label.replace(" ", "")) or {}
        build = (chapter.get(str(s.entry)) or {}).get(str(d.variant)) or {}
        coordinate = f"{destination['tile'].column},{destination['tile'].row}"
        force_android = coordinate in (build.get("force_android_cells") or [])
        record = (build.get("cell_map") or {}).get(coordinate)
        # Only an explicit current MC binding can scope a saved build to this sheet.
        scoped = mapping.get("mc_id") == d.mc_id and mapping.get("source") != "numeric_fallback"
        remap = None
        if scoped and record:
            remote = any(k in record for k in ("src_chapter", "src_cpk", "src_palette"))
            if remote:
                remap = {"status": "remote_source_not_reinterpreted", "record": record}
            else:
                agrees = (record.get("mobile_col"), record.get("mobile_row")) == (
                    source["tile"].column, source["tile"].row)
                remap = {"status": "agrees" if agrees else "disagrees", "record": record,
                    "binding": "exact_chapter_entry_variant_and_existing_mc_mapping"}
        return {"manual_family_conflict": conflict, "manual_variant_disagreement": variant_disagreement,
                "force_android_cell": bool(scoped and force_android), "saved_remap": remap}

    def witness(self, source, destination):
        if not source or not destination or not source["static"] or not destination["static"]:
            return None
        native = source["tile"]
        if not native.informative:
            return None
        manual = self.manual(source, destination)
        if manual["force_android_cell"]:
            return None
        remap = manual["saved_remap"]
        if remap and remap["status"] == "agrees":
            return "manual_cell_remap"
        fp = self.projected_fp(destination)
        if not fp or not fp["informative"]:
            return None
        if native.exact == fp["exact"]:
            return "exact_projected_pixel"
        if native.topology == fp["topology"]:
            return "palette_shape"
        return None


def _layer_pairs(a, b, explicit=None):
    pairs = explicit if explicit is not None else [
        [i, i] for i, layer in enumerate(a.layers) if layer is not None]
    if not isinstance(pairs, (list, tuple)) or (a.width, a.height) != (b.width, b.height) or not pairs:
        raise ValueError("Map pairing requires equal tile dimensions and nonempty layer alignment")
    if any(not isinstance(pair, (list, tuple)) or len(pair) != 2 or
           any(type(v) is not int or v < 0 for v in pair) for pair in pairs):
        raise ValueError("Layer alignment must contain nonnegative integer pairs")
    if len({p[0] for p in pairs}) != len(pairs) or len({p[1] for p in pairs}) != len(pairs):
        raise ValueError("Layer alignment must be one-to-one")
    for left, right in pairs:
        if (left >= len(a.layers) or right >= len(b.layers) or a.layers[left] is None or b.layers[right] is None
                or len(a.layers[left]) != a.width*a.height or len(b.layers[right]) != b.width*b.height):
            raise ValueError("Aligned layer is absent or incomplete")
    return [list(pair) for pair in pairs]


def _pair_analysis(a, b, tiles, layers, min_tiles, min_positions, min_coverage):
    witnesses, positions = {}, set()
    eligible = anchors = invalid = 0
    distinct = set()
    conflicts = Counter()
    for left, right in layers:
        for i, (sw, dw) in enumerate(zip(a.layers[left], b.layers[right])):
            src, dst = tiles.ref(a, sw), tiles.ref(b, dw)
            if not src or not dst:
                invalid += 1
                continue
            manual = tiles.manual(src, dst)
            for key in ("manual_family_conflict", "manual_variant_disagreement"):
                conflicts[key] += int(manual[key])
            if manual["saved_remap"] and manual["saved_remap"]["status"] == "disagrees":
                conflicts["manual_cell_remap_disagreement"] += 1
            if not src["tile"].informative or not src["static"] or not dst["static"]:
                continue
            eligible += 1
            kind = tiles.witness(src, dst)
            if kind:
                anchors += 1
                distinct.add(src["tile"].topology or src["tile"].exact)
                witnesses[left, i] = kind
                positions.add((i % a.width, i // a.width))
    coverage = anchors / eligible if eligible else 0.0
    spread = bool(positions and len({x for x, _ in positions}) > 1 and len({y for _, y in positions}) > 1)
    qualifies = (len(distinct) >= min_tiles and anchors >= min_positions and coverage >= min_coverage
                 and spread and not invalid and not any(conflicts.values()))
    return {"independent_content_tiles": len(distinct), "anchor_positions": anchors,
        "eligible_static_positions": eligible, "anchor_coverage": round(coverage, 6),
        "spatial_spread": spread, "unresolved_cell_positions": invalid,
        "witness_types": dict(sorted(Counter(witnesses.values()).items())),
        "manual_disagreements": {k: v for k, v in sorted(conflicts.items()) if v},
        "qualifies": qualifies}, witnesses, distinct


def _explicit_pairs(manifest, maps):
    if manifest is not None and not isinstance(manifest, dict):
        raise ValueError("Map pair manifest must be an object")
    records = [] if manifest is None else manifest.get("pairs", [])
    if not isinstance(records, list):
        raise ValueError("Map pair manifest 'pairs' must be a list")
    confirmed, blocked, seen = [], set(), set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Map pair records must be objects")
        if not all(isinstance(record.get(key), str) for key in ("mobile", "android")):
            raise ValueError("Map pair identities must be strings")
        a, b = maps.get(record.get("mobile")), maps.get(record.get("android"))
        if a is None or b is None or a.platform != "mobile" or b.platform != "android":
            raise ValueError("Map pair references an unknown Mobile/Android identity")
        key = a.id, b.id
        if key in seen:
            raise ValueError("Duplicate/conflicting map pair manifest record")
        seen.add(key)
        if record.get("confirmed") is not True:
            blocked.add(key)
            continue
        if not isinstance(record.get("evidence"), str) or not record["evidence"].strip():
            raise ValueError("Confirmed map pairs need a nonempty evidence description")
        for name, m in (("mobile_sha256", a), ("android_sha256", b)):
            if name in record and not isinstance(record[name], str):
                raise ValueError("Map pair source hash must be a string: " + name)
            if record.get(name) and record[name] != m.raw_sha256:
                raise ValueError("Map pair source hash is stale: " + name)
        layers = _layer_pairs(a, b, record.get("layers"))
        confirmed.append((a, b, layers, record["evidence"]))
    return sorted(confirmed, key=lambda row: (row[0].id, row[1].id)), blocked


def build_map_context_report(corpus, manifest=None, *, min_anchor_tiles=4,
                             min_anchor_positions=16, min_anchor_coverage=0.75):
    if (min_anchor_tiles < 2 or min_anchor_positions < 2 or
            not 0 < min_anchor_coverage <= 1):
        raise ValueError("Map anchor thresholds must require distinct, distributed evidence")
    maps = corpus.map_data
    if not any(m.platform == "mobile" for m in maps.values()) or not any(m.platform == "android" for m in maps.values()):
        raise ValueError("Map context requires readable Mobile and Android maps")
    tiles = _Tiles(corpus)
    confirmed, blocked = _explicit_pairs(manifest, maps)
    manually_selected = {a.id for a, _, _, _ in confirmed}
    android_index = defaultdict(list)
    for m in sorted(maps.values(), key=lambda m: m.id):
        if m.platform == "android":
            android_index[layout_signature(m)].append(m)
    candidates, accepted = [], []
    for a, b, layers, evidence in confirmed:
        score, witnesses, distinct = _pair_analysis(a, b, tiles, layers,
            min_anchor_tiles, min_anchor_positions, min_anchor_coverage)
        pair = {"id": "map_pair/" + hashlib.sha256((a.id+"|"+b.id).encode()).hexdigest(),
            "mobile": a.id, "android": b.id, "layers": layers, "status": "EXPLICITLY_CONFIRMED",
            "identity_confidence": "HIGH", "evidence": evidence, "metrics": score}
        accepted.append((pair, a, b, witnesses, distinct))
    for a in sorted((m for m in maps.values() if m.platform == "mobile"), key=lambda m: m.id):
        if not any(layer is not None for layer in a.layers):
            continue
        qualified = []
        for b in android_index.get(layout_signature(a), []):
            if (a.id, b.id) in blocked or a.id in manually_selected:
                continue
            layers = _layer_pairs(a, b)
            score, witnesses, distinct = _pair_analysis(a, b, tiles, layers,
                min_anchor_tiles, min_anchor_positions, min_anchor_coverage)
            pair = {"id": "map_pair/" + hashlib.sha256((a.id+"|"+b.id).encode()).hexdigest(),
                "mobile": a.id, "android": b.id, "layers": layers,
                "status": "CONTENT_CANDIDATE" if score["qualifies"] else "INSUFFICIENT_EVIDENCE",
                "identity_confidence": "MEDIUM" if score["qualifies"] else "LOW",
                "evidence": "full_layout_colour_partition_and_independent_content_witnesses",
                "numeric_map_id_used_for_selection": False, "metrics": score}
            candidates.append(pair)
            if score["qualifies"]:
                qualified.append((pair, a, b, witnesses, distinct))
        if len(qualified) == 1:
            qualified[0][0]["status"] = "UNIQUE_STRONG_CONTENT_CANDIDATE"
            accepted.extend(qualified)
        elif len(qualified) > 1:
            for pair, *_ in qualified:
                pair["status"] = "AMBIGUOUS_CONTENT_CANDIDATE"
    edge_groups, disagreements = {}, []
    for pair, a, b, witnesses, distinct in accepted:
        for left, right in pair["layers"]:
            for i, (sw, dw) in enumerate(zip(a.layers[left], b.layers[right])):
                src, dst = tiles.ref(a, sw), tiles.ref(b, dw)
                if not src or not dst:
                    continue
                key = src["tile"].id, dst["tile"].id
                if key not in edge_groups:
                    manual = tiles.manual(src, dst)
                    remap_conflict = bool(manual["saved_remap"] and manual["saved_remap"]["status"] == "disagrees")
                    conflict = manual["manual_family_conflict"] or manual["manual_variant_disagreement"] or remap_conflict
                    edge_groups[key] = {"source": key[0], "destination": key[1],
                        "relation": "map_coordinate_candidate", "confidence": "LOW" if conflict else "MEDIUM",
                        "evidence_types": ["map_coordinate"], "manual_evidence": manual,
                        "coordinate_count": 0, "coordinate_samples": [], "map_pairs": set(),
                        "neighbourhood_supported_positions": 0, "independent_witness_tiles": 0,
                        "has_confirmed_map_pair": False, "historical_identity_established": False,
                        "sheet_cell_reordered": (src["tile"].column, src["tile"].row) != (
                            dst["tile"].column, dst["tile"].row),
                        "animated_or_unverified_base_cell": not (src["static"] and dst["static"]),
                        "android_header_requested_variants": set(),
                        "used_for_family_or_cell_map_mutation": False, "_hash": hashlib.sha256()}
                    visual = tiles.witness(src, dst)
                    edge_groups[key]["visual_or_manual_witness"] = visual or "NO_STATIC_VISUAL_MATCH"
                    if conflict:
                        disagreements.append({"source": key[0], "destination": key[1],
                            "kind": "map_coordinate_vs_manual_evidence", "manual": manual,
                            "action": "retained_manual_answer_review_required"})
                edge = edge_groups[key]
                edge["animated_or_unverified_base_cell"] |= not (src["static"] and dst["static"])
                edge["coordinate_count"] += 1
                edge["map_pairs"].add(pair["id"])
                edge["android_header_requested_variants"].add(b.slots[dst["slot"]]["variant"])
                x, y = i % a.width, i // a.width
                coordinate = {"map_pair": pair["id"], "mobile_layer": left, "android_layer": right,
                              "x": x, "y": y, "mobile_slot": src["slot"], "android_slot": dst["slot"]}
                if len(edge["coordinate_samples"]) < 8:
                    edge["coordinate_samples"].append(coordinate)
                edge["_hash"].update((str((pair["id"], left, right, x, y)) + "\n").encode())
                independent = len(distinct - {src["tile"].topology or src["tile"].exact})
                edge["independent_witness_tiles"] = max(edge["independent_witness_tiles"], independent)
                neighbours = [(x-1,y), (x+1,y), (x,y-1), (x,y+1)]
                if sum((left, ny*a.width+nx) in witnesses for nx,ny in neighbours
                       if 0 <= nx < a.width and 0 <= ny < a.height) >= 2:
                    edge["neighbourhood_supported_positions"] += 1
                edge["has_confirmed_map_pair"] |= pair["status"] == "EXPLICITLY_CONFIRMED"
    source_alts, destination_alts = defaultdict(set), defaultdict(set)
    for src, dst in edge_groups:
        source_alts[src, dst.rsplit("/cell/",1)[0]].add(dst)
        destination_alts[src.rsplit("/cell/",1)[0], dst].add(src)
    edges = []
    for (src, dst), edge in sorted(edge_groups.items()):
        edge["ambiguous_cell_identity"] = (len(source_alts[src,dst.rsplit("/cell/",1)[0]]) > 1 or
            len(destination_alts[src.rsplit("/cell/",1)[0],dst]) > 1)
        manual = edge["manual_evidence"]
        conflict = any(manual[k] for k in ("manual_family_conflict", "manual_variant_disagreement")) or (
            manual["saved_remap"] and manual["saved_remap"]["status"] == "disagrees")
        if not conflict:
            if edge["has_confirmed_map_pair"]:
                edge["confidence"] = "HIGH"
            elif edge["independent_witness_tiles"] < min_anchor_tiles:
                edge["confidence"] = "LOW"
        if edge["neighbourhood_supported_positions"]:
            edge["evidence_types"].append("map_neighbourhood")
        if edge["has_confirmed_map_pair"]:
            edge["evidence_types"].append("manual_map_confirmation")
        edge["coordinate_sha256"] = edge.pop("_hash").hexdigest()
        edge["map_pairs"] = sorted(edge["map_pairs"])
        edge["android_header_requested_variants"] = sorted(edge["android_header_requested_variants"])
        edge["requires_review"] = True
        edges.append(edge)
    endpoints = {e[key] for e in edges for key in ("source", "destination")}
    return {"schema_version": SCHEMA_VERSION, "milestone": 4, "mode": "map-context",
        "summary": {"mobile_maps": sum(m.platform == "mobile" for m in maps.values()),
            "android_maps": sum(m.platform == "android" for m in maps.values()),
            "layout_pair_candidates": len(candidates), "explicitly_confirmed_pairs": len(confirmed),
            "mobile_maps_with_multiple_layout_candidates": sum(n > 1 for n in Counter(
                p["mobile"] for p in candidates).values()),
            "layout_candidates_with_manual_disagreement": sum(bool(p["metrics"]["manual_disagreements"])
                for p in candidates),
            "maximum_distinct_drawing_witnesses": max((p["metrics"]["independent_content_tiles"]
                for p in candidates), default=0),
            "unique_strong_content_pairs": sum(p[0]["status"] == "UNIQUE_STRONG_CONTENT_CANDIDATE" for p in accepted),
            "ambiguous_map_candidates": sum(p["status"] == "AMBIGUOUS_CONTENT_CANDIDATE" for p in candidates),
            "coordinate_cell_edges": len(edges), "ambiguous_cell_edges": sum(e["ambiguous_cell_identity"] for e in edges),
            "reordered_coordinate_edges": sum(e["sheet_cell_reordered"] for e in edges),
            "coordinate_edges_without_static_visual_match": sum(e["visual_or_manual_witness"] == "NO_STATIC_VISUAL_MATCH" for e in edges),
            "manual_disagreements": len(disagreements)},
        "policy": {"numeric_map_ids_are_not_identity": True, "full_layout_topology_required_for_auto": True,
            "min_anchor_tiles": min_anchor_tiles, "min_anchor_positions": min_anchor_positions,
            "min_anchor_coverage": min_anchor_coverage, "tied_map_candidates_remain_ambiguous": True,
            "animation_or_unknown_static_status_cannot_anchor": True,
            "own_tile_excluded_from_independent_witness_count": True,
            "provenance_or_manual_mapping_not_rewritten": True, "coordinate_sample_limit": 8},
        "sources": sorted(corpus.sources, key=lambda s: s["path"]),
        "tileset_occurrences": [record(s) for s in sorted(corpus.sheets, key=lambda s: s.id)],
        "tile_occurrences": [record(t) for t in sorted(corpus.tiles, key=lambda t: (t.sheet_id,t.cell))
                             if t.id in endpoints],
        "map_inventory": [m.metadata() for m in sorted(maps.values(), key=lambda m: m.id)],
        "map_pair_candidates": candidates, "map_pairs": [entry[0] for entry in accepted],
        "map_context_evidence": edges, "disagreements": disagreements,
        "methods": {"map_context": "COMPLETE_CONSERVATIVE_CANDIDATES", "fuzzy": "NOT STARTED"},
        "warnings": sorted(corpus.warnings, key=lambda w: (w["source"], w["stage"], w["message"]))}
