"""Independent event/connection dossiers; never infer map identity from tiles.

Existing verified readers own all binary layouts. Packet observations are static
evidence, not a VM traversal, map confirmation, or a reconstruction donor plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
import struct

from ..field.map_load import parse_map_events
from ..field.scheduler import Event
from ..field import vm_vars as AV, vm_ops as AO
from ..mobile import field_vm as MV
from ..mobile.maps import map_bytes, parse_map
from ..mobile.tables import parse_pack_directory
from ..maps.mobile import parse_mpkh_index


def digest(value):
    return hashlib.sha256(value).hexdigest()


def _json_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


# Byte correspondence only. Equal encodings are not a claim that platform-specific
# variable banks, references or runtime state have equal semantics.
CONTROL_OPS = {0x03, 0x04, 0x06, 0x3d, 0x3f, 0x40, 0x41, 0x57, 0x66, 0x6b}


@dataclass
class EventMap:
    id: str
    platform: str
    map_id: int
    source_file: str
    offset: int
    size_bytes: int
    raw_sha256: str
    events: list[dict]
    chapter: str | None = None
    group: int | None = None
    name: str = ""

    def metadata(self):
        return {key: getattr(self, key) for key in (
            "id", "platform", "map_id", "source_file", "offset", "size_bytes",
            "raw_sha256", "chapter", "group", "name")} | {"event_count": len(self.events)}


@dataclass
class EventCorpus:
    maps: dict[str, EventMap] = field(default_factory=dict)
    sources: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)


def _events(raw, events, offset, header_size):
    """Attach checked record/packet spans to already parsed events.

    Checking the parser's consumed spans prevents truncated packet slices from
    becoming evidence. This does not rediscover event locations or parse scripts.
    """
    result = []
    for event in events:
        start = offset
        if raw[offset:offset + header_size] != event.header[:header_size]:
            raise ValueError("Parsed event header does not match the source span")
        offset += header_size
        if offset + 2 > len(raw) or int.from_bytes(raw[offset:offset+2], "big") != len(event.scripts):
            raise ValueError("Truncated/mismatched event command count")
        offset += 2
        packets = []
        for index, packet in enumerate(event.scripts):
            if (offset >= len(raw) or raw[offset] != len(packet)
                    or offset + 1 + len(packet) > len(raw)
                    or raw[offset+1:offset+1+len(packet)] != packet or not packet):
                raise ValueError("Incomplete or empty event packet")
            packets.append({"index": index, "offset": offset + 1, "length": len(packet),
                            "sha256": digest(packet), "bytes": packet})
            offset += len(packet) + 1
        header = event.header
        result.append({"id": event.id, "offset": start, "end": offset,
            "sha256": digest(raw[start:offset]),
            "controls": {"event_id": event.id, "rectangle": list(header[2:6]),
                         "header_byte_6": header[6], "type": event.type, "boot": event.boot},
            "packets": packets})
    return result


def capture_mobile_events(corpus, files, chapter):
    try:
        directory = parse_pack_directory(files["boot_data.dat"])
    except (IndexError, KeyError, ValueError, TypeError, struct.error) as exc:
        corpus.warnings.append({"source": f"{chapter}/boot_data.dat", "message": str(exc)})
        return
    for mid, (pack, offset, size) in sorted(directory.items()):
        try:
            raw = map_bytes(files, mid, directory)
            if raw is None or len(raw) != size:
                raise ValueError("Missing/truncated indexed Mobile map")
            parsed = parse_map(raw)
            count_offset = parsed["npc_offset"]
            if (not 35 <= count_offset < len(raw) or raw[count_offset] != len(parsed["npcs"])
                    or parsed["end"] > len(raw)):
                raise ValueError("Incomplete Mobile event region")
            events = [Event(n["record"], n["commands"]) for n in parsed["npcs"]]
            result = EventMap(f"mobile/{chapter}/mpk/{pack}/map/{mid}", "mobile", mid,
                f"mpk{pack}.dat", offset, size, digest(raw),
                _events(raw, events, count_offset+1, 60), chapter=chapter, name=parsed["name"])
            corpus.maps[result.id] = result
        except (IndexError, KeyError, ValueError, TypeError, struct.error) as exc:
            corpus.warnings.append({"source": f"{chapter}/mpk/{pack}/map/{mid}", "message": str(exc)})


def capture_android_events(corpus, files):
    for name, index in sorted(files.items()):
        match = re.fullmatch(r"mpkh(\d+)\.dat", name)
        if not match:
            continue
        group = int(match[1])
        try:
            packs = parse_mpkh_index(index)
        except (IndexError, ValueError, TypeError, struct.error) as exc:
            corpus.warnings.append({"source": name, "message": str(exc)})
            continue
        for pack, entries in enumerate(packs):
            filename = f"mpk{group}_{pack}.dat"
            blob = files.get(filename, b"")
            for mid, offset, size in entries:
                try:
                    raw = blob[offset:offset+size]
                    if len(raw) != size or size < 5:
                        raise ValueError("Missing/truncated indexed Android map")
                    edo = int.from_bytes(raw[:4], "big")
                    events = parse_map_events(raw, edo)
                    result = EventMap(f"android/mpkh/{group}/pack/{pack}/map/{mid}", "android", mid,
                        filename, offset, size, digest(raw), _events(raw, events, edo+5, 63), group=group)
                    corpus.maps[result.id] = result
                except (IndexError, KeyError, ValueError, TypeError, struct.error) as exc:
                    corpus.warnings.append({"source": f"android/{group}/{pack}/{mid}", "message": str(exc)})


def _signature(m):
    return [{"controls": event["controls"], "packets": [p["bytes"].hex()
            for p in event["packets"] if p["bytes"][0] in CONTROL_OPS]} for event in m.events]


def _literal_bank2(packet, platform):
    if len(packet) < 3 or packet[:2] != b"\x6b\x02" or len(packet) != 3+6*packet[2]:
        return None
    keys = [int.from_bytes(packet[p:p+2], "big", signed=True) for p in range(3, len(packet), 6)]
    if len(set(keys)) != len(keys) or any(not 0 <= key < 32 for key in keys):
        return None
    # Both existing native models, rather than a second operand interpreter.
    if platform == "mobile":
        state = MV.MField()
        MV.run_op(state, packet, [0]*17)
        return {str(key): state.get_var(2, key) for key in sorted(keys)}
    state = AV.FieldMem()
    AO.run_vm_op(state, packet, [0]*17, {})
    def signed(value):
        return value - (1 << 32) if value & (1 << 31) else value
    return {str(key): signed(AV.get_variable(state, 2, key)) for key in sorted(keys)}


def transitions(m):
    """Adjacent literal bank-2 write + CallEvent(0x104,0), never a low-byte guess.

    The five parameters follow the reviewed common-event convention, retained as
    a raw tuple. A branch may bypass even adjacent writes; only entry-linear
    two-packet events have no preceding/following control-flow ambiguity here.
    """
    result = []
    for event in m.events:
        for left, right in zip(event["packets"], event["packets"][1:]):
            call = right["bytes"]
            if (len(call) != 7 or call[0] != 0x66 or call[2] != 0
                    or call[3:] != b"\x01\x04\x00\x00"):
                continue
            values = _literal_bank2(left["bytes"], m.platform)
            if values is None or not all(str(i) in values for i in range(5)):
                continue
            result.append({"map": m.id, "event_id": event["id"], "controls": event["controls"],
                "write_packet": _packet_record(left), "call_packet": _packet_record(right),
                "bank2_values": values, "parameters": [values[str(i)] for i in range(5)],
                "entry_linear_two_packet_event": left["index"] == 0 and len(event["packets"]) == 2,
                "execution": "static_candidate_not_executed",
                "semantic_basis": "review common event 0x104 before interpreting the parameter tuple"})
    return result


def _packet_record(p):
    return {k: v for k, v in p.items() if k != "bytes"} | {"hex": p["bytes"].hex()}


def _scope(a, b):
    return (a.platform == b.platform and (a.chapter == b.chapter if a.platform == "mobile" else a.group == b.group))


def _transition_key(t):
    return {"controls": t["controls"], "bank2_values": t["bank2_values"]}


def audit_event_pair(corpus, mobile_id, android_id):
    mobile, android = corpus.maps[mobile_id], corpus.maps[android_id]
    if mobile.platform != "mobile" or android.platform != "android":
        raise ValueError("The selected pair must be Mobile then Android")
    left, right = _signature(mobile), _signature(android)
    signatures = {key: _json_digest(_signature(m)) for key, m in corpus.maps.items()}
    signature = _json_digest(left)
    by_map = {key: transitions(m) for key, m in corpus.maps.items()}
    mobile_matches = sorted(k for k, m in corpus.maps.items() if m.platform == "mobile" and signatures[k] == signature)
    android_matches = sorted(k for k, m in corpus.maps.items() if m.platform == "android" and signatures[k] == signature)
    outgoing = []
    for a in by_map[mobile_id]:
        for b in by_map[android_id]:
            if _transition_key(a) == _transition_key(b):
                outgoing.append({"mobile": a, "android": b})
    incoming = []
    ma = [(m, t) for m in corpus.maps.values() if _scope(m, mobile)
          for t in by_map[m.id] if t["parameters"][0] == mobile.map_id]
    aa = [(m, t) for m in corpus.maps.values() if _scope(m, android)
          for t in by_map[m.id] if t["parameters"][0] == android.map_id]
    for a, at in ma:
        for b, bt in aa:
            if _transition_key(at) == _transition_key(bt):
                incoming.append({"mobile_source": a.metadata(), "android_source": b.metadata(),
                                 "mobile": at, "android": bt})
    common = []
    for target in (mobile, android):
        for m in corpus.maps.values():
            if _scope(m, target) and m.map_id == 10000:
                for e in m.events:
                    if e["id"] == 0x104:
                        common.append({"map": m.metadata(), "event_id": e["id"], "offset": e["offset"],
                            "sha256": e["sha256"], "packets": [_packet_record(p) for p in e["packets"]]})
    distinct_parameters = {tuple(pair["mobile"]["parameters"]) for pair in outgoing}
    sufficient = len(distinct_parameters) >= 2 and bool(incoming) and len(mobile.events) >= 3 and left == right
    status = ("EVENT_PATTERN_AGREES_REVIEW_REQUIRED" if sufficient and len(android_matches) == 1
              else "AMBIGUOUS_EVENT_PATTERN" if sufficient else "INSUFFICIENT_EVENT_EVIDENCE")
    return {"schema": "fforacle.tileset_genealogy.event_identity/1", "mode": "event-identity",
        "status": status, "confirmed": False, "independent_of_tile_matching": True,
        "identity_basis": "event_or_story_review", "review_reference": "",
        "sources": sorted(corpus.sources, key=lambda s: json.dumps(s, sort_keys=True)),
        "selected_pair": {"mobile": mobile.metadata(), "android": android.metadata()},
        "summary": {"mobile_maps_examined": sum(m.platform == "mobile" for m in corpus.maps.values()),
            "android_maps_examined": sum(m.platform == "android" for m in corpus.maps.values()),
            "mobile_event_pattern_matches": len(mobile_matches), "android_event_pattern_matches": len(android_matches),
            "matched_outgoing_parameter_blocks": len(outgoing), "matched_incoming_parameter_blocks": len(incoming),
            "selected_control_event_records": len(left), "warnings": len(corpus.warnings)},
        "event_signature": signature, "selected_signatures_equal": left == right,
        "mobile_candidates": mobile_matches, "android_candidates": android_matches,
        "selected_events": {m.platform: [{"controls": e["controls"], "offset": e["offset"],
             "end": e["end"], "sha256": e["sha256"], "packets": [_packet_record(p) for p in e["packets"]]}
             for e in m.events] for m in (mobile, android)},
        "matched_outgoing": sorted(outgoing, key=lambda r: json.dumps(r, sort_keys=True)),
        "matched_incoming": sorted(incoming, key=lambda r: json.dumps(r, sort_keys=True)),
        "common_routines_for_review": sorted(common, key=lambda r: json.dumps(r, sort_keys=True)),
        "policy": {"tile_pixels_used": False, "tile_layers_used_for_identity": False,
            "sheet_or_manual_mapping_used": False, "numeric_map_id_alone_is_evidence": False,
            "runtime_reachability_proved": False, "automatic_confirmation": False,
            "source_bound_map_confirmation_requires_written_review": True,
            "offset_origin": "Event/packet offsets are relative to the map record; map.offset is relative to its pack",
            "scope": "incoming links are chapter/group scoped; byte-identical packets need semantic review",
            "limitations": ["Selected packet signature is byte correspondence, not execution equivalence",
                "Static adjacency does not prove a branch cannot bypass the write",
                "No dynamic, indirect, common-call graph or story-state execution",
                "No layer alignment is inferred; no tile or palette provenance is promoted"]},
        "warnings": sorted(corpus.warnings, key=lambda w: json.dumps(w, sort_keys=True))}


def markdown_event_identity(report):
    pair = report["selected_pair"]
    metrics = "\n".join(f"| {k.replace('_', ' ')} | {v} |" for k, v in report["summary"].items())
    return f"""# Independent event / connection review

Status: **{report['status']}**. This is a dossier, not a map confirmation.

Mobile: `{pair['mobile']['id']}`. Android: `{pair['android']['id']}`.

| Metric | Count |
| --- | ---: |
{metrics}

The review uses event controls and static literal writes/calls only. Tile artwork,
sheet assignments, fuzzy matches and tile layouts select no relationship here.
The JSON retains exact map hashes, record offsets, packet bytes/hashes, alternatives,
outgoing/incoming parameters and the common routines that require semantic review.

The routine at event 0x104 must be reviewed before the five parameters can be
called map/layer/x/y/direction. Conditional reachability, runtime state and indirect
transitions remain outside this audit. Numeric IDs alone establish no identity.

No confirmation, layer alignment, manual override, donor plan or recovered tile is
created automatically. Write a separately reviewed source-bound confirmation only
when independent evidence supports it; retain ambiguity otherwise.
"""
