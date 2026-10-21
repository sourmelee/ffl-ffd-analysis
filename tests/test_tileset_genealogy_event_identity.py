"""Retail-free checks for independent event evidence and its review boundary."""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from ffd.field.scheduler import Event
from ffd.tileset_genealogy.event_identity import (
    EventCorpus, EventMap, _events, _literal_bank2, audit_event_pair,
    capture_android_events, capture_mobile_events, transitions,
)
from ffd.tileset_genealogy.reporting import json_text
from tools.tileset_map_identity import main
from tests.test_tileset_genealogy_map_sources import index, mobile_source


CALL = bytes.fromhex("66010001040000")


def bulk(destination, x=3, y=4, extras=None):
    values = {0: destination, 1: 0, 2: x, 3: y, 4: 1, **(extras or {})}
    return b"\x6b\x02" + bytes([len(values)]) + b"".join(
        struct.pack(">hi", key, value) for key, value in values.items())


def npc(eid, scripts, x=1, y=2, header_size=60):
    header = bytearray(header_size)
    struct.pack_into(">H", header, 0, eid)
    header[2:9] = bytes([x, y, 1, 1, 0, 1, 6])
    return bytes(header) + struct.pack(">H", len(scripts)) + b"".join(bytes([len(p)]) + p for p in scripts)


def event_map(platform, mid=7, chapter="A", group=2, scripts=None):
    blocks = scripts or [(1, [b"\x57"]), (2, [bulk(10), CALL]), (3, [bulk(11, 5, 6), CALL])]
    size = 60 if platform == "mobile" else 63
    raw = b"".join(npc(eid, packets, x=eid % 16, header_size=size) for eid, packets in blocks)
    events = []
    for eid, packets in blocks:
        header = npc(eid, packets, x=eid % 16, header_size=size)[:size]
        events.append(Event(header, packets))
    name = f"mobile/{chapter}/mpk/0/map/{mid}" if platform == "mobile" else f"android/mpkh/{group}/pack/0/map/{mid}"
    return EventMap(name, platform, mid, "synthetic.dat", 16, len(raw), hashlib.sha256(raw).hexdigest(),
        _events(raw, events, 0, size), chapter=chapter if platform == "mobile" else None,
        group=group if platform == "android" else None)


def fixture():
    c = EventCorpus()
    a, b = event_map("mobile"), event_map("android")
    source = [(4, [bulk(7, 8, 9), CALL])]
    neighbours = [event_map("mobile", 10, scripts=source), event_map("android", 10, scripts=source)]
    common = [(0x104, [bytes.fromhex("411f00000001000200030004")])]
    neighbours += [event_map("mobile", 10000, scripts=common), event_map("android", 10000, scripts=common)]
    c.maps = {m.id: m for m in [a, b, *neighbours]}
    return c, a, b


class TestIndependentEventEvidence(unittest.TestCase):
    def test_unique_control_pattern_with_reciprocal_links_remains_unconfirmed(self):
        c, a, b = fixture()
        before = copy.deepcopy(c)
        report = audit_event_pair(c, a.id, b.id)
        self.assertEqual(report["status"], "EVENT_PATTERN_AGREES_REVIEW_REQUIRED")
        self.assertEqual(report["summary"]["matched_outgoing_parameter_blocks"], 2)
        self.assertEqual(report["summary"]["matched_incoming_parameter_blocks"], 1)
        self.assertEqual(len(report["common_routines_for_review"]), 2)
        self.assertIs(report["confirmed"], False)
        self.assertIs(report["policy"]["automatic_confirmation"], False)
        self.assertIs(report["policy"]["tile_pixels_used"], False)
        self.assertEqual(c, before)

    def test_full_map_ids_do_not_define_the_event_signature(self):
        c, a, b = fixture()
        different = event_map("android", 987)
        c.maps = {a.id: a, different.id: different}
        report = audit_event_pair(c, a.id, different.id)
        self.assertTrue(report["selected_signatures_equal"])
        self.assertFalse(report["confirmed"])

    def test_duplicate_android_event_patterns_remain_ambiguous(self):
        c, a, b = fixture()
        other = event_map("android", 999, group=8)
        c.maps[other.id] = other
        report = audit_event_pair(c, a.id, b.id)
        self.assertEqual(report["status"], "AMBIGUOUS_EVENT_PATTERN")
        self.assertEqual(set(report["android_candidates"]), {b.id, other.id})
        self.assertFalse(report["confirmed"])

    def test_same_numeric_id_with_different_events_does_not_match(self):
        c, a, b = fixture()
        b.events[1]["controls"]["rectangle"][0] += 1
        report = audit_event_pair(c, a.id, b.id)
        self.assertFalse(report["selected_signatures_equal"])
        self.assertEqual(report["status"], "INSUFFICIENT_EVENT_EVIDENCE")

    def test_renamed_repeated_single_portal_does_not_inflate_distinct_evidence(self):
        c, a, b = fixture()
        for m in (a, b):
            m.events[2]["packets"][0]["bytes"] = bulk(10)
        report = audit_event_pair(c, a.id, b.id)
        self.assertEqual(report["summary"]["matched_outgoing_parameter_blocks"], 2)
        self.assertEqual(report["status"], "INSUFFICIENT_EVENT_EVIDENCE")

    def test_incoming_map_numbers_are_scoped_to_chapter_and_android_group(self):
        c, a, b = fixture()
        c.maps = {a.id: a, b.id: b,
                  (m := event_map("mobile", 10, chapter="Elsewhere", scripts=[(4, [bulk(7, 8, 9), CALL])])).id: m,
                  (m := event_map("android", 10, group=8, scripts=[(4, [bulk(7, 8, 9), CALL])])).id: m}
        report = audit_event_pair(c, a.id, b.id)
        self.assertEqual(report["matched_incoming"], [])

    def test_shared_encoding_is_not_a_runtime_equivalence_claim(self):
        c, a, b = fixture()
        report = audit_event_pair(c, a.id, b.id)
        self.assertFalse(report["policy"]["runtime_reachability_proved"])
        self.assertTrue(all(t["mobile"]["execution"] == "static_candidate_not_executed" for t in report["matched_outgoing"]))
        self.assertTrue(all(t["mobile"]["entry_linear_two_packet_event"] for t in report["matched_outgoing"]))

    def test_conditional_prefix_is_not_mistaken_for_entry_linear_execution(self):
        m = event_map("mobile", scripts=[(4, [b"\x3f\x00\x02", bulk(7), CALL])])
        self.assertFalse(transitions(m)[0]["entry_linear_two_packet_event"])

    def test_reordered_corpus_is_deterministic(self):
        c, a, b = fixture()
        result = json_text(audit_event_pair(c, a.id, b.id))
        c.maps = dict(reversed(list(c.maps.items())))
        self.assertEqual(json_text(audit_event_pair(c, a.id, b.id)), result)

    def test_wrong_platform_is_rejected(self):
        c, a, b = fixture()
        with self.assertRaises(ValueError):
            audit_event_pair(c, b.id, a.id)


class TestLiteralPacketEvidence(unittest.TestCase):
    def test_both_existing_native_vm_models_agree_including_signed_values(self):
        packet = bulk(123, extras={5: -1, 9: -2147483648, 10: 2147483647})
        self.assertEqual(_literal_bank2(packet, "mobile"), _literal_bank2(packet, "android"))
        self.assertEqual(_literal_bank2(packet, "mobile")["5"], -1)

    def test_truncated_oversized_duplicate_and_invalid_keys_are_unassessed(self):
        packet = bulk(7)
        bad = [packet[:-1], packet+b"\x00", b"\x6b\x02\x01"+struct.pack(">hi", -1, 4),
               b"\x6b\x02\x02"+struct.pack(">hihi", 0, 7, 0, 8)]
        for value in bad:
            self.assertIsNone(_literal_bank2(value, "mobile"))

    def test_missing_fields_never_default_to_zero_or_stale_state(self):
        packet = b"\x6b\x02\x01"+struct.pack(">hi", 0, 7)
        m = event_map("mobile", scripts=[(1, [packet, CALL])])
        self.assertFalse(transitions(m))

    def test_indirect_call_wrong_event_and_nonzero_entry_are_not_warps(self):
        for call in (bytes.fromhex("66010101040000"), bytes.fromhex("66010002040000"),
                     bytes.fromhex("66010001040001")):
            self.assertFalse(transitions(event_map("mobile", scripts=[(1, [bulk(7), call])])))

    def test_intervening_command_cannot_reuse_a_prior_write(self):
        self.assertFalse(transitions(event_map("mobile", scripts=[(1, [bulk(7), b"\x57", CALL])])))

    def test_direct_map_changes_are_not_guessed_from_old_helper_layouts(self):
        self.assertFalse(transitions(event_map("mobile", scripts=[(1, [bytes.fromhex("410000070000000300040001")])])) )


class TestVerifiedEventReaders(unittest.TestCase):
    def mobile_files(self):
        files = mobile_source()
        raw = bytearray(files["mpk0.dat"])
        raw[40] = 1
        raw.extend(npc(3, [bulk(10), CALL]))
        boot = bytearray(64)
        struct.pack_into(">I", boot, 36, 64)
        boot.extend(index(raw))
        return {"boot_data.dat": bytes(boot), "mpk0.dat": bytes(raw)}

    def android_files(self):
        raw = bytes(4)+bytes([1])+npc(3, [bulk(10), CALL], header_size=63)
        return {"mpkh2.dat": index(raw), "mpk2_0.dat": raw}

    def test_native_adapters_reuse_readers_and_preserve_exact_source_offsets(self):
        c = EventCorpus()
        m, a = self.mobile_files(), self.android_files()
        before = copy.deepcopy((m, a))
        capture_mobile_events(c, m, "A")
        capture_android_events(c, a)
        self.assertFalse(c.warnings)
        self.assertEqual(len(c.maps), 2)
        for record in c.maps.values():
            data = m["mpk0.dat"] if record.platform == "mobile" else a["mpk2_0.dat"]
            self.assertEqual(record.raw_sha256, hashlib.sha256(data).hexdigest())
            for event in record.events:
                for packet in event["packets"]:
                    self.assertEqual(data[packet["offset"]:packet["offset"]+packet["length"]], packet["bytes"])
        self.assertEqual((m, a), before)

    def test_tile_and_sprite_changes_do_not_enter_identity_signature(self):
        c = EventCorpus()
        m, a = self.mobile_files(), self.android_files()
        capture_mobile_events(c, m, "A")
        capture_android_events(c, a)
        left, right = sorted(c.maps, reverse=True)
        report = audit_event_pair(c, left, right)
        self.assertTrue(report["selected_signatures_equal"])
        raw = bytearray(m["mpk0.dat"])
        raw[35:39] = b"\x0f\x0e\x0d\x0c"  # Different tile cells.
        raw[41+43:41+46] = b"\x00\x63\x07"  # Different sprite/palette.
        m["mpk0.dat"] = bytes(raw)
        capture_mobile_events(c, m, "A")
        self.assertTrue(audit_event_pair(c, left, right)["selected_signatures_equal"])

    def test_incomplete_source_record_is_warning_not_evidence(self):
        c = EventCorpus()
        files = self.android_files()
        files["mpk2_0.dat"] = files["mpk2_0.dat"][:-1]
        capture_android_events(c, files)
        self.assertFalse(c.maps)
        self.assertTrue(c.warnings)

    def test_forged_incomplete_parsed_packet_is_rejected(self):
        raw = npc(3, [bulk(10), CALL])
        with self.assertRaises(ValueError):
            _events(raw[:-1], [Event(raw[:60], [bulk(10), CALL])], 0, 60)

    def test_missing_mobile_boot_and_bad_android_index_are_warnings(self):
        c = EventCorpus()
        capture_mobile_events(c, {}, "Unavailable")
        with patch("ffd.tileset_genealogy.event_identity.parse_mpkh_index", side_effect=struct.error("truncated")):
            capture_android_events(c, {"mpkh2.dat": b"bad"})
        self.assertFalse(c.maps)
        self.assertEqual(len(c.warnings), 2)

    def test_cli_outputs_unconfirmed_draft_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            sp, obb = folder/"A.sp", folder/"android.obb"
            sp.write_bytes(b"source"); obb.write_bytes(b"android source")
            out = folder/"reports"/"audit.json"
            args = ["--sp", str(sp), "--obb", str(obb), "--mobile", "mobile/A/mpk/0/map/7",
                    "--android", "android/mpkh/2/pack/0/map/7", "--out", str(out)]
            with patch("tools.tileset_map_identity.parse_sp", return_value=self.mobile_files()), patch(
                    "tools.tileset_map_identity.load_zip_container", return_value=self.android_files()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            draft = json.loads(out.with_name("audit-draft-map-pairs.json").read_text())
            self.assertFalse(draft["pairs"][0]["confirmed"])
            self.assertFalse(draft["pairs"][0]["independent_of_tile_matching"])
            self.assertEqual(draft["pairs"][0]["layers"], [])
            before = out.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
            self.assertEqual(out.read_bytes(), before)
            self.assertEqual(sp.read_bytes(), b"source")
            self.assertEqual(obb.read_bytes(), b"android source")


@unittest.skipUnless(os.environ.get("FFL_JVM_TESTS") == "1", "set FFL_JVM_TESTS=1 for original-jar checks")
class TestOriginalMobileDestinationOperands(unittest.TestCase):
    def test_original_map_loader_and_map_change_use_the_observed_five_tuples(self):
        from ffd.mobile.jvm import MobileJVM, available, default_sp
        if not available() or not default_sp("Chapter5").is_file():
            self.skipTest("requires the user's Mobile jar, Chapter5.sp and Java")
        # User media stays in memory under the existing read-only JVM oracle.
        with MobileJVM() as jvm:
            jvm.boot(default_sp("Chapter5"), seed=1)
            jvm.step(40)
            jvm.call("j", "q", "(I)Z", 0)
            for args in ([2001, 0, 7, 16, 0], [2000, 0, 5, 4, 1], [2002, 0, 9, 18, 0]):
                with self.subTest(args=args):
                    self.assertTrue(jvm.call("i", "a", "([I)Z", args+[0])["ret"])
                    player = jvm.get(["i", "k:[I"])
                    self.assertEqual(jvm.get(["i", "c:I"]), args[0])
                    self.assertEqual([player[i] for i in (2, 3, 4, 23)], args[1:])
            packet = b"\x41\x00"+struct.pack(">5h", 2001, 0, 7, 16, 0)
            jvm.call("i", "b", "([B[I)V", [b if b < 128 else b-256 for b in packet], [0]*17)
            self.assertEqual(jvm.get(["i", "g:[I"]), [2001, 0, 7, 16, 0, 0])


if __name__ == "__main__":
    unittest.main()
