"""Map identities and source-bound navigation links, separate from tile mappings.

Event/layout equality proposes candidates only. A saved navigation choice is not
a historical identity confirmation and is never consumed by genealogy analysis.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import struct

from .android import parse_android_map_chunk
from .mobile import parse_mobile_map_chunk, parse_mpkh_index, scan_mobile_mpk_chunks
from ..mobile.tables import parse_pack_directory
from ..tilesets.matching import source_chapter


def android_preview_map(raw):
    """Adapt verified tile planes to the existing GUI renderer's tuple format.

    The old preview reader rejected some valid small maps before consulting the
    engine reader and could flatten absent planes. Do not fork the native decoder.
    """
    from ..field.map_header import load_map_info
    try:
        native = load_map_info(raw, 4)
        w, h = native["words"][0xdc18], native["words"][0xdc1c]
        if not (0 < w <= 512 and 0 < h <= 512):
            return None
        if native["end"] > len(raw):
            raise ValueError("Truncated map header")
        layers = []
        for layer in native["layers"]:
            if not layer["tiles"]:
                layers.append([])
                continue
            plane = layer["tile_data"]
            if len(plane) != w * h * 2:
                raise ValueError("Truncated map plane")
            layers.append([(0, word[0] >> 8, word[0] & 255) for word in struct.iter_unpack("<H", plane)])
        return {"w": w, "h": h, "layers": layers, "n_layers": len(layers),
                "end_field": int.from_bytes(raw[:4], "big"), "tile_start": None}
    except (ValueError, IndexError, KeyError, TypeError, struct.error):
        legacy = parse_android_map_chunk(raw)
        if legacy:
            legacy["_legacy_decode"] = True
        return legacy


@dataclass
class MapRecord:
    key: str
    platform: str
    map_id: int | None
    pack: int
    parsed: dict
    raw_hash: str
    slot: str = ""
    group: int | None = None
    offset: int = 0

    @property
    def label(self):
        p = self.parsed
        location = (f"[{self.slot}] mpk{self.pack}/map{self.map_id}"
                    if self.platform == "mobile" else f"mpkh{self.group}/p{self.pack}/map{self.map_id}")
        if self.map_id is None:
            location = f"[{self.slot}] mpk{self.pack} @0x{self.offset:x} (unindexed)"
        return f"{location}  {p['w']}×{p['h']}  {p.get('name', '')}".strip()


@dataclass
class MapCatalogue:
    mobile: list = field(default_factory=list)
    android: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def records(self):
        return {r.key: r for r in self.mobile + self.android}

    @classmethod
    def collect(cls, data):
        result = cls()
        seen = {}
        for slot, files in data.sp_slots.items():
            if not files:
                continue
            chapter = source_chapter(getattr(data, "sp_paths", {}), slot)
            try:
                directory = parse_pack_directory(files["boot_data.dat"]) if "boot_data.dat" in files else {}
                packs = defaultdict(list)
                for mid, (pack, off, size) in directory.items():
                    packs[pack].append((mid, off, size))
                for name, blob in sorted(files.items()):
                    match = re.fullmatch(r"mpk(\d+)\.dat", name)
                    if not match:
                        continue
                    pack = int(match[1])
                    entries = scan_mobile_mpk_chunks(blob, packs.get(pack, []) if directory else None)
                    for entry in entries:
                        off, size = entry["offset"], entry["chunk_size"]
                        raw, parsed = bytes(blob[off:off+size]), dict(entry["parsed"])
                        mid = entry.get("map_id")
                        suffix = f"map/{mid}" if mid is not None else f"offset/{off}"
                        key = f"mobile/{chapter}/mpk/{pack}/{suffix}"
                        digest = hashlib.sha256(raw).hexdigest()
                        if key in seen:
                            if seen[key] != digest:
                                result.warnings.append(f"Conflicting source identity: {key}")
                            continue
                        seen[key] = digest
                        parsed.update(_key=key, _map_id=mid, _raw_chunk=raw)
                        result.mobile.append(MapRecord(key, "mobile", mid, pack, parsed, digest, slot, offset=off))
            except (ValueError, KeyError, IndexError, TypeError, struct.error) as exc:
                result.warnings.append(f"{slot}: {exc}")
        obb = {Path(k).name: v for k, v in (data.obb_files or {}).items()}
        for name, index in sorted(obb.items()):
            match = re.fullmatch(r"mpkh(\d+)\.dat", name)
            if not match:
                continue
            group = int(match[1])
            try:
                for pack, entries in enumerate(parse_mpkh_index(index)):
                    blob = obb.get(f"mpk{group}_{pack}.dat", b"")
                    for mid, off, size in entries:
                        if size <= 0 or off < 0 or off + size > len(blob):
                            continue
                        raw = bytes(blob[off:off+size])
                        parsed = android_preview_map(raw)
                        if not parsed:
                            continue
                        key = f"android/mpkh/{group}/pack/{pack}/map/{mid}"
                        parsed.update(_key=key, _mpkh=str(group), _pack=pack, _raw_chunk=raw,
                                      _hdr=raw[:40].hex(" "))
                        result.android.append(MapRecord(key, "android", mid, pack, parsed,
                            hashlib.sha256(raw).hexdigest(), group=group, offset=off))
            except (ValueError, KeyError, IndexError, TypeError, struct.error) as exc:
                result.warnings.append(f"{name}: {exc}")
        result.android.sort(key=lambda r: (r.group, r.pack, r.map_id))
        order = {slot: index for index, slot in enumerate(data.sp_slots)}
        result.mobile.sort(key=lambda r: (order[r.slot], r.pack, r.map_id if r.map_id is not None else r.offset))
        return result


@dataclass(frozen=True)
class MapCandidate:
    key: str
    reasons: tuple
    status: str = "candidate"


class PairChoices:
    """Read/write only explicit user navigation choices. No automatic saves."""
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.document = {"version": 1, "pairs": []}
        self.session = {}
        self.error = ""
        if self.path and self.path.exists():
            try:
                value = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(value, dict) or value.get("version") != 1 or not isinstance(value.get("pairs"), list):
                    raise ValueError("Unsupported map-pair choices file")
                if any(not isinstance(row, dict) for row in value["pairs"]):
                    raise ValueError("Invalid map-pair choice record")
                self.document = value
            except (OSError, ValueError) as exc:
                self.error = str(exc)

    @property
    def pairs(self):
        return [dict(r, remembered=True) for r in self.document["pairs"]
                if isinstance(r, dict) and isinstance(r.get("mobile"), str)
                and isinstance(r.get("mobile_sha256"), str)
                and (r["mobile"], r["mobile_sha256"]) not in self.session] + list(self.session.values())

    def remember(self, left, right, persist=False):
        mobile, android = (left, right) if left.platform == "mobile" else (right, left)
        if mobile.platform != "mobile" or android.platform != "android":
            raise ValueError("Choose one Mobile and one Android map")
        row = {"mobile": mobile.key, "android": android.key,
               "mobile_sha256": mobile.raw_hash, "android_sha256": android.raw_hash,
               "kind": "navigation_choice"}
        rows = [r for r in self.document["pairs"] if not (r.get("mobile") == mobile.key
                and r.get("mobile_sha256") == mobile.raw_hash)] + [row]
        document = {**self.document, "pairs": rows}
        if persist and self.path:
            if self.error:
                raise ValueError(f"Saved choices could not be read; not overwriting them: {self.error}")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            temporary.replace(self.path)
        if persist:
            self.document = document
            self.session.pop((mobile.key, mobile.raw_hash), None)
        else:
            self.session[(mobile.key, mobile.raw_hash)] = dict(row, remembered=False)


class CounterpartIndex:
    def __init__(self, records, *, events=None, layouts=None, reviewed=(), choices=None):
        self.records = records
        self.choices = choices or PairChoices()
        self.reviewed = list(reviewed)
        self.warnings = []
        self.events, self.layouts = events or {}, layouts or {}
        self.event_buckets, self.layout_buckets = defaultdict(list), defaultdict(list)
        for key, signature in self.events.items():
            if key in records and signature:
                self.event_buckets[signature].append(key)
        for key, signature in self.layouts.items():
            if key in records and signature:
                self.layout_buckets[signature].append(key)

    @classmethod
    def build(cls, catalogue, slots, paths, obb, choices):
        from ..tileset_genealogy.event_identity import (EventCorpus, capture_mobile_events,
            capture_android_events, _signature)
        from ..tileset_genealogy.map_context_sources import capture_mobile, capture_android
        from ..tileset_genealogy.map_context import layout_signature
        from ..tileset_genealogy.model import Corpus
        event_corpus, context = EventCorpus(), Corpus()
        seen = set()
        for slot, files in slots.items():
            if not files:
                continue
            chapter = source_chapter(paths, slot)
            if chapter in seen:
                continue
            seen.add(chapter)
            capture_mobile_events(event_corpus, files, chapter)
            capture_mobile(context, files, chapter)
        flat = {Path(k).name: v for k, v in (obb or {}).items()}
        capture_android_events(event_corpus, flat)
        capture_android(context, flat)
        events = {}
        for key, m in event_corpus.maps.items():
            signature = _signature(m)
            # Empty event banks are not identity evidence.
            if signature and any(e["packets"] for e in signature):
                events[key] = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
        layouts = {key: layout_signature(m) for key, m in context.map_data.items()
                   if any(layer and len(set(layer)) >= 4 for layer in m.layers)}
        manifest = Path(__file__).resolve().parents[2] / "docs/development/evidence/tileset_genealogy_chapter5_2000_2001.json"
        reviewed = json.loads(manifest.read_text(encoding="utf-8")).get("pairs", []) if manifest.exists() else []
        result = cls(catalogue.records, events=events, layouts=layouts, reviewed=reviewed, choices=choices)
        result.warnings = event_corpus.warnings + context.warnings + catalogue.warnings
        return result

    def _valid_pair(self, row):
        if not isinstance(row, dict):
            return False
        if not all(isinstance(row.get(k), str) and row[k] for k in
                   ("mobile", "android", "mobile_sha256", "android_sha256")):
            return False
        mobile, android = self.records.get(row.get("mobile")), self.records.get(row.get("android"))
        return bool(mobile and android and mobile.platform == "mobile" and android.platform == "android"
            and row.get("mobile_sha256") == mobile.raw_hash and row.get("android_sha256") == android.raw_hash)

    def candidates(self, key):
        if key not in self.records:
            return []
        source = self.records[key]
        reasons, status = defaultdict(list), {}
        for kind, rows in (("saved choice", self.choices.pairs), ("reviewed pair", self.reviewed)):
            for row in rows:
                if not self._valid_pair(row) or (kind == "reviewed pair" and row.get("confirmed") is not True):
                    continue
                if key not in (row["mobile"], row["android"]):
                    continue
                other = row["android"] if source.platform == "mobile" else row["mobile"]
                chosen_status = ("session choice" if kind == "saved choice" and not row.get("remembered") else kind)
                reasons[other].append(chosen_status)
                if kind == "reviewed pair" and row.get("layers"):
                    reasons[other].append("reviewed layer alignment is limited")
                if status.get(other) not in ("saved choice", "session choice"):
                    status[other] = chosen_status
        for signature, buckets, label in ((self.events.get(key), self.event_buckets, "event controls/packets agree"),
                                         (self.layouts.get(key), self.layout_buckets, "tile repetition layout agrees")):
            if signature:
                for other in buckets.get(signature, []):
                    if self.records[other].platform != source.platform:
                        reasons[other].append(label)
        priority = {"session choice": 0, "saved choice": 1, "reviewed pair": 2, "candidate": 3}
        return sorted((MapCandidate(other, tuple(why), status.get(other, "candidate"))
                       for other, why in reasons.items()), key=lambda c: (priority[c.status], c.key))

    def preferred(self, key):
        candidates = self.candidates(key)
        for kind in ("session choice", "saved choice", "reviewed pair"):
            selected = [c for c in candidates if c.status == kind]
            if selected:
                return selected[0] if len(selected) == 1 else None
        return None

    def aligned_layer(self, source_key, target_key, layer):
        """Return only an independently reviewed, source-bound plane alignment.

        Navigation choices and matching dimensions alone do not align cells.
        These manifests describe identity coordinates, not resized/offset maps.
        """
        source, target = self.records.get(source_key), self.records.get(target_key)
        if source is None or target is None or (source.parsed["w"], source.parsed["h"]) != (target.parsed["w"], target.parsed["h"]):
            return None
        for row in self.reviewed:
            if not self._valid_pair(row) or row.get("confirmed") is not True:
                continue
            if row.get("independent_of_tile_matching") is not True:
                continue
            if {source_key, target_key} != {row["mobile"], row["android"]}:
                continue
            for left, right in row.get("layers", []):
                if source.platform == "mobile" and layer == left:
                    return right
                if source.platform == "android" and layer == right:
                    return left
        return None
