"""Map adapters over the existing JVM/ARM-verified readers; no binary parser fork."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import struct

from ..field.chips import ChipWorld, load_chip_attribute
from ..field.map_header import load_map_info
from ..maps.mobile import parse_mpkh_index
from ..mobile.maps import map_bytes, parse_capk, parse_map
from ..mobile.tables import parse_pack_directory


@dataclass
class ContextMap:
    id: str
    platform: str
    width: int
    height: int
    layers: list
    slots: dict
    source_file: str = ""
    offset: int = 0
    size_bytes: int = 0
    raw_sha256: str = ""
    chapter: str | None = None
    map_id: int = 0
    group: int | None = None
    pack: int = 0
    name: str = ""
    name_id: int | None = None
    animated: set = field(default_factory=set)
    animation_known_slots: set = field(default_factory=set)
    reader: str = ""
    attribute_source_sha256: str | None = None

    def metadata(self):
        return {k: getattr(self, k) for k in ("id", "platform", "width", "height", "slots",
            "source_file", "offset", "size_bytes", "raw_sha256", "chapter", "map_id", "group",
            "pack", "name", "name_id", "reader", "attribute_source_sha256")} | {
            "active_layers": [i for i, layer in enumerate(self.layers) if layer is not None],
            "animation_known_slots": sorted(self.animation_known_slots),
            "animated_base_cells": [list(v) for v in sorted(self.animated)]}


def _warn(corpus, source, error):
    corpus.warnings.append({"source": source, "stage": "map_context_reader", "message": str(error)})


def capture_mobile(corpus, files, chapter):
    try:
        directory = parse_pack_directory(files["boot_data.dat"])
    except (IndexError, KeyError, ValueError) as exc:
        _warn(corpus, chapter, exc)
        return
    animation_cache = {}
    attribute_hash = hashlib.sha256(files["capk.dat"]).hexdigest() if "capk.dat" in files else None
    for mid, (pack, off, size) in sorted(directory.items()):
        try:
            raw = map_bytes(files, mid, directory)
            if raw is None or len(raw) != size:
                raise ValueError("Missing/truncated indexed Mobile map")
            m = parse_map(raw)
            if not 0 <= m["tile_end"] <= m["npc_offset"] < len(raw) or m["end"] > len(raw):
                raise ValueError("Incomplete/overlapping Mobile map sections")
            if not 0 < m["w"] <= 512 or not 0 < m["h"] <= 512:
                continue  # Common-event / non-field records are not drawable maps.
            slots = {i: {"entry": entry, "palette": m["palettes"][i]}
                     for i, entry in enumerate(m["tilesets"]) if entry >= 0}
            result = ContextMap(f"mobile/{chapter}/mpk/{pack}/map/{mid}", "mobile",
                m["w"], m["h"], m["layers"], slots, f"mpk{pack}.dat", off, size,
                hashlib.sha256(raw).hexdigest(), chapter, mid, None, pack,
                name=m["name"], reader="ffd.mobile.maps.parse_map", attribute_source_sha256=attribute_hash)
            if any(L is not None and len(L) != result.width * result.height for L in result.layers):
                raise ValueError("Incomplete Mobile tile layer")
            for slot, ref in slots.items():
                entry = ref["entry"]
                if entry not in animation_cache:
                    try:
                        animation_cache[entry] = parse_capk(files["capk.dat"], entry)["tiles"]
                    except (IndexError, KeyError, ValueError, TypeError):
                        animation_cache[entry] = None
                records = animation_cache[entry]
                if records is not None:
                    ref["attribute_cell_count"] = len(records)
                    result.animation_known_slots.add(slot)
                    result.animated.update((slot, cell) for cell, record in enumerate(records)
                                           if record[3] or record[10])
                    if m["flags"] & 0x100000:
                        result.animated.update((slot, cell) for cell in range(len(records)))
            corpus.map_data[result.id] = result
        except (IndexError, KeyError, TypeError, ValueError, struct.error) as exc:
            _warn(corpus, f"{chapter}/mpk/{pack}/map/{mid}", exc)


def capture_android(corpus, files):
    import re
    animation_cache = {}
    attribute_hash = hashlib.sha256(files["capk.dat"]).hexdigest() if "capk.dat" in files else None
    for name, data in sorted(files.items()):
        match = re.fullmatch(r"mpkh(\d+)\.dat", name)
        if not match:
            continue
        group = int(match[1])
        try:
            packs = parse_mpkh_index(data)
        except (IndexError, ValueError, struct.error) as exc:
            _warn(corpus, name, exc)
            continue
        for pack, entries in enumerate(packs):
            pack_name = f"mpk{group}_{pack}.dat"
            blob = files.get(pack_name, b"")
            for mid, off, size in entries:
                try:
                    raw = blob[off:off+size]
                    if len(raw) != size:
                        raise ValueError("Missing/truncated indexed Android map")
                    m = load_map_info(raw, 4)
                    if m["end"] > len(raw):
                        raise ValueError("Incomplete Android map header")
                    w, h = m["words"][0xdc18], m["words"][0xdc1c]
                    if not 0 < w <= 512 or not 0 < h <= 512:
                        continue
                    layers = []
                    for layer in m["layers"]:
                        if not layer["tiles"]:
                            layers.append(None)
                        elif len(layer["tile_data"]) != w*h*2:
                            raise ValueError("Incomplete Android tile layer")
                        else:
                            # The verified reader exposes raw in-memory u16 planes.
                            layers.append([word[0] for word in struct.iter_unpack("<H", layer["tile_data"])])
                    slots = {hook[1]: {"mc_id": hook[2], "variant": hook[3]}
                             for hook in m["hooks"] if hook[0] == "FieldClass::LoadChipImage" and hook[2] >= 0}
                    result = ContextMap(f"android/mpkh/{group}/pack/{pack}/map/{mid}", "android",
                        w, h, layers, slots, pack_name, off, size, hashlib.sha256(raw).hexdigest(),
                        map_id=mid, group=group, pack=pack, name_id=m["words"][0x5b4],
                        reader="ffd.field.map_header.load_map_info(pos=4)", attribute_source_sha256=attribute_hash)
                    for slot, ref in slots.items():
                        mc = ref["mc_id"]
                        if mc not in animation_cache:
                            try:
                                world = ChipWorld(1, 1, [])
                                load_chip_attribute(world, files["capk.dat"], 0, mc)
                                animation_cache[mc] = world.records[0][:world.tinfo[0][3]]
                            except (IndexError, KeyError, ValueError, TypeError, struct.error):
                                animation_cache[mc] = None
                        records = animation_cache[mc]
                        if records is not None:
                            ref["attribute_cell_count"] = len(records)
                            result.animation_known_slots.add(slot)
                            result.animated.update((slot, cell) for cell, record in enumerate(records)
                                                   if record[3] or record[10])
                    corpus.map_data[result.id] = result
                except (IndexError, KeyError, TypeError, ValueError, struct.error) as exc:
                    _warn(corpus, f"android/{group}/{pack}/{mid}", exc)
