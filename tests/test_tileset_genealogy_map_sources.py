"""Retail-free integration checks against the unchanged verified map readers."""
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from ffd.tileset_genealogy.map_context import build_map_context_report
from ffd.tileset_genealogy.map_context_sources import capture_android, capture_mobile
from ffd.tileset_genealogy.model import Corpus
from ffd.tileset_genealogy.reporting import json_text
from tests.test_field_chips import capk
from tests.test_tileset_genealogy_map_context import confirmed, fixture
from tools.tileset_genealogy import main


def index(raw):
    return bytes(4) + bytes([1, 1, 2, 1, 1, 7]) + struct.pack(">H", len(raw))


def mobile_source(flags=2):
    raw = bytearray(35)
    raw[5:11] = bytes([0, 255, 0, 0, 2, 2])
    struct.pack_into(">I", raw, 30, flags)
    raw.extend(bytes([0, 1, 2, 3, 0, 0]))  # layer, zero triggers, zero NPCs
    struct.pack_into(">I", raw, 0, len(raw)-5)
    boot = bytearray(64)
    struct.pack_into(">I", boot, 36, 64)
    boot.extend(index(raw))
    # Mobile has BE pointers with no Android count prefix.
    attrs = struct.pack(">IH", 4, 4) + bytes(7) + struct.pack(">I", 1 << 8) + bytes(3)
    attrs += bytes(4) + (1 << 23).to_bytes(3, "big") + bytes(7) + bytes(2)
    return {"boot_data.dat": bytes(boot), "mpk0.dat": bytes(raw), "capk.dat": attrs}


def android_source():
    raw = bytearray(26)
    struct.pack_into(">hhh", raw, 6, 42, 2, 2)
    raw[25] = 3
    # All layer headers precede all planes. Layer 0 absent, 1 has both extra
    # planes, 2 has tiles only. Endian and layer flattening mistakes are visible.
    raw.extend(bytes(7) + bytes([1, 1, 1, 0, 0, 0, 0]) + bytes([1, 0, 0, 0, 0, 0, 0]))
    raw.extend(struct.pack("<4H", 0x0102, 0x0003, 0x0100, 0x0001))
    raw.extend(bytes([9]*4) + bytes([8]*4) + struct.pack("<4H", 3, 2, 1, 0))
    raw.extend(bytes(6) + bytes([0, 2, 1, 3]) + bytes(3+7+1+3+1))
    return {"mpkh2.dat": index(raw), "mpk2_0.dat": bytes(raw),
            "capk.dat": capk(([(0, 0)]*4, 0, 0), ([(1 << 8, 0)]*4, 0, 0))}


class TestVerifiedMapAdapters(unittest.TestCase):
    def test_mobile_preserves_absent_layer_and_animation_flags(self):
        c, files = Corpus(), mobile_source()
        before = copy.deepcopy(files)
        capture_mobile(c, files, "A")
        m = c.map_data["mobile/A/mpk/0/map/7"]
        self.assertEqual(m.layers, [None, [0, 1, 2, 3]])
        self.assertEqual(m.slots, {0: {"entry": 0, "palette": 0, "attribute_cell_count": 4}})
        self.assertEqual(m.animation_known_slots, {0})
        self.assertEqual(m.animated, {(0, 1), (0, 2)})
        self.assertEqual(m.raw_sha256, hashlib.sha256(files["mpk0.dat"]).hexdigest())
        self.assertFalse(c.warnings)
        self.assertEqual(files, before)

    def test_mobile_palette_animation_is_not_a_static_witness(self):
        c = Corpus()
        capture_mobile(c, mobile_source(2 | 0x100000), "A")
        self.assertEqual(next(iter(c.map_data.values())).animated, {(0, i) for i in range(4)})

    def test_android_retains_layer_indices_word_endianness_and_header_variants(self):
        c, files = Corpus(), android_source()
        capture_android(c, files)
        m = c.map_data["android/mpkh/2/pack/0/map/7"]
        self.assertEqual(m.layers, [None, [0x0102, 3, 0x0100, 1], [3, 2, 1, 0]])
        self.assertEqual(m.slots[1], {"mc_id": 1, "variant": 3, "attribute_cell_count": 4})
        self.assertEqual(m.animated, {(1, i) for i in range(4)})
        self.assertEqual(m.name_id, 42)
        self.assertEqual((m.map_id, m.group, m.pack), (7, 2, 0))
        self.assertFalse(c.warnings)

    def test_missing_attributes_remain_unknown_on_both_platforms(self):
        for reader, files in ((capture_mobile, mobile_source()), (capture_android, android_source())):
            del files["capk.dat"]
            c = Corpus()
            reader(c, files, "A") if reader is capture_mobile else reader(c, files)
            m = next(iter(c.map_data.values()))
            self.assertFalse(m.animation_known_slots)

    def test_truncated_indexed_maps_are_warned_and_excluded(self):
        for reader, files, pack in ((capture_mobile, mobile_source(), "mpk0.dat"),
                                   (capture_android, android_source(), "mpk2_0.dat")):
            files[pack] = files[pack][:-1]
            c = Corpus()
            reader(c, files, "A") if reader is capture_mobile else reader(c, files)
            self.assertFalse(c.map_data)
            self.assertEqual(c.warnings[0]["stage"], "map_context_reader")

    def test_overlapping_mobile_sections_are_excluded(self):
        files = mobile_source()
        files["mpk0.dat"] = bytes(4) + files["mpk0.dat"][4:]
        c = Corpus()
        capture_mobile(c, files, "A")
        self.assertFalse(c.map_data)
        self.assertIn("overlapping", c.warnings[0]["message"])


class TestMapContextCLI(unittest.TestCase):
    def test_malformed_manifest_values_fail_explicitly(self):
        c, a, b, _ = fixture()
        malformed = [[], {"pairs":{}}, {"pairs":[{}]},
            {"pairs":[{"mobile":[],"android":b.id}]}, confirmed(a,b,mobile_sha256=False)]
        for manifest in malformed:
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                build_map_context_report(c, manifest)

    def test_headless_outputs_manifest_identity_and_unchanged_inputs(self):
        c, a, b, _ = fixture()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root/"pairs.json"
            manifest.write_text(json.dumps(confirmed(a, b)), encoding="utf-8")
            before = manifest.read_bytes()
            out = root/"out.json"
            with patch("tools.tileset_genealogy.collect", return_value=c) as collect:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["map-context", "--obb", str(root/"android"),
                        "--out", str(out), "--map-pairs", str(manifest),
                        "--review-dir", str(root/"review")]), 0)
                    self.assertEqual(main(["report", "--input", str(out)]), 0)
            self.assertTrue(collect.call_args.kwargs["map_context"])
            self.assertTrue(collect.call_args.kwargs["keep_images"])
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["explicitly_confirmed_pairs"], 1)
            self.assertEqual(report["sources"][0]["role"], "map_pair_manifest")
            self.assertEqual(manifest.read_bytes(), before)
            self.assertTrue(out.with_suffix(".md").exists())
            self.assertTrue((root/"review"/"index.json").exists())

    def test_confirmed_pair_order_does_not_change_output(self):
        c, a, b, _ = fixture()
        other = copy.deepcopy(b)
        other.id = "android/mpkh/9/pack/0/map/7"
        c.map_data[other.id] = other
        manifest = confirmed(a, b)
        manifest["pairs"].extend(confirmed(a, other)["pairs"])
        first = build_map_context_report(c, manifest)
        manifest["pairs"].reverse()
        self.assertEqual(json_text(first), json_text(build_map_context_report(c, manifest)))


if __name__ == "__main__":
    unittest.main()
