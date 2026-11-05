"""Retail-free milestone 1 fixtures and adversarial exact-genealogy checks."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.tileset_genealogy.analyze import build_report, compare_sheets
from ffd.tileset_genealogy.fingerprints import add_sheet, fingerprint
from ffd.tileset_genealogy.inventory import (
    collect, inventory_android_maps, inventory_mobile, mapping_evidence,
)
from ffd.tileset_genealogy.model import Corpus, Provenance, Sheet, reconstruction_grade
from ffd.tileset_genealogy.reporting import contact_sheets, json_text
from tools.tileset_genealogy import main


def tile(seed, size=16):
    """Every fixture has hand-defined, distinct non-flat pixel content."""
    im = Image.new("RGBA", (size, size), (seed, seed * 3 % 256, 30, 255))
    im.putpixel((seed % size, seed // size % size), (250, 241, seed, 255))
    return im


def sheet(corpus, chapter, cells, *, entry=0, palette=0, columns=None, mapping=None):
    columns = columns or len(cells)
    assert len(cells) % columns == 0
    image = Image.new("RGBA", (columns * 16, len(cells) // columns * 16))
    for i, im in enumerate(cells):
        image.paste(im, (i % columns * 16, i // columns * 16))
    metadata = {} if mapping is None else {"android_mapping": mapping}
    s = Sheet(f"mobile/{chapter}/cpk/0/entry/{entry}/palette/{palette}", "mobile",
        "synthetic", image.width, image.height, 16, 16, chapter=chapter, pack=0,
        entry=entry, palette=palette, metadata=metadata)
    add_sheet(corpus, s, image, keep_image=True)
    return s


def pair(left, right, **kwargs):
    c = Corpus()
    a = sheet(c, "Chapter1", left)
    b = sheet(c, "Chapter3", right, **kwargs)
    return compare_sheets([t for t in c.tiles if t.sheet_id == a.id],
                          [t for t in c.tiles if t.sheet_id == b.id], min_shared=2)


def mobile_files(alternate=True):
    """Valid boot index and IC/CPK fixture; rendered by existing retail readers."""
    ic = (b"ic" + struct.pack(">HHB", 32, 16, 3)
          + bytes([0, 0, 0, 0, 0, 255, 0, 255, 0]) + b"\xff"
          + bytes([0x12, 0x21, 0x12, 0x21] * 8) * 8)
    if alternate:
        chunk = struct.pack(">II", 8, 8 + len(ic)) + ic + bytes(
            [0, 0, 0, 0, 0, 255, 255, 255, 0])
    else:
        chunk = struct.pack(">I", 4) + ic
    boot = bytearray(64)
    struct.pack_into(">I", boot, 48, 64)
    boot.extend(b"\0\0\0\0\x01\x01\x02\x01\x01\x07" + struct.pack(">H", len(chunk)))
    return {"boot_data.dat": bytes(boot), "cpk0.dat": chunk}


def android_map(mc=17, variant=2):
    """1x1, no tile layer, exact streaming header for existing engine reader."""
    chunk = bytearray(26)
    struct.pack_into(">hh", chunk, 8, 1, 1)
    chunk.extend(b"\0" * 6 + bytes([mc, variant, 255, 0]))
    return bytes(chunk)


def scratchpad(files):
    """Minimal uncompressed SP directory, independent of the production writer."""
    names = bytearray()
    entries = bytearray()
    payload = bytearray()
    for name, blob in files.items():
        entries.extend(struct.pack(">III", 2 + 13 * len(files) + len(names), len(payload), 0) + b"\0")
        names.extend(name.encode("ascii"))
        payload.extend(blob)
    directory = struct.pack(">H", len(files)) + entries + names + b"\0"
    return (bytes(64 + 16804) + struct.pack(">I", len(directory))
            + bytes(5) + directory + payload)


class TestExactGenealogy(unittest.TestCase):
    def test_identical(self):
        r = pair([tile(1), tile(2)], [tile(1), tile(2)])
        self.assertEqual(r["relation"], "identical")
        self.assertEqual(r["score"], 1)

    def test_reordered_cells(self):
        r = pair([tile(1), tile(2), tile(3)], [tile(3), tile(1), tile(2)])
        self.assertEqual(r["relation"], "reordered")
        self.assertEqual(r["reordered_unambiguous_pairs"], 3)
        self.assertTrue(all(m["reordered"] for m in r["matches"]))

    def test_grid_position_not_linear_cell_index(self):
        c = Corpus()
        a = sheet(c, "A", [tile(i) for i in range(1, 5)], columns=4)
        b = sheet(c, "B", [tile(i) for i in range(1, 5)], columns=2)
        r = compare_sheets([t for t in c.tiles if t.sheet_id == a.id],
                           [t for t in c.tiles if t.sheet_id == b.id], min_shared=2)
        self.assertEqual(r["reordered_unambiguous_pairs"], 2)
        self.assertEqual(r["relation"], "reordered")

    def test_subset_and_superset_added_removed(self):
        small, large = [tile(1), tile(2)], [tile(3), tile(2), tile(1)]
        a, b = pair(small, large), pair(large, small)
        self.assertEqual(a["relation"], "subset")
        self.assertEqual(b["relation"], "superset")
        self.assertEqual(a["destination_new_unique"], 1)
        self.assertEqual(b["source_unmatched_unique"], 1)

    def test_subset_stable_under_permutation(self):
        a = pair([tile(1), tile(2)], [tile(1), tile(2), tile(3)])
        b = pair([tile(2), tile(1)], [tile(3), tile(2), tile(1)])
        for key in ("relation", "source_coverage", "destination_coverage", "shared_unique_visible"):
            self.assertEqual(a[key], b[key])

    def test_duplicate_cells_remain_ambiguous(self):
        r = pair([tile(1), tile(1), tile(2)], [tile(2), tile(1), tile(1)])
        duplicates = [m for m in r["matches"] if m["occurrence_identity"] == "AMBIGUOUS"]
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0]["source_cells"], [0, 1])
        self.assertEqual(duplicates[0]["destination_cells"], [1, 2])
        self.assertFalse(duplicates[0]["reordered"])

    def test_many_grass_and_blank_cells_are_not_many_votes(self):
        blank = Image.new("RGBA", (16, 16))
        self.assertIsNone(pair([tile(1)] * 50 + [blank] * 10,
                               [blank] * 10 + [tile(1)] * 50))

    def test_flat_only_sheets_do_not_seed_families(self):
        flat = Image.new("RGBA", (16, 16), "green")
        self.assertIsNone(pair([flat] * 2, [flat] * 2))

    def test_palette_only_is_not_exact(self):
        recolored = tile(1).copy()
        recolored.putdata([(255-r, 255-g, 255-b, a) for r, g, b, a in tile(1).getdata()])
        self.assertNotEqual(fingerprint(tile(1))["exact"], fingerprint(recolored)["exact"])
        self.assertIsNone(pair([tile(1), tile(2)], [recolored, tile(2)]))

    def test_fuzzy_change_not_automatically_merged(self):
        changed = tile(1).copy()
        changed.putpixel((0, 0), (1, 3, 31, 255))
        self.assertNotEqual(fingerprint(tile(1))["exact"], fingerprint(changed)["exact"])

    def test_transparent_hidden_rgb_normalized(self):
        a = Image.new("RGBA", (16, 16), (1, 2, 3, 0))
        b = Image.new("RGBA", (16, 16), (255, 255, 255, 0))
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertTrue(fingerprint(a)["transparent"])

    def test_dimensions_are_in_fingerprint(self):
        a = Image.new("RGBA", (8, 16), "red")
        b = Image.new("RGBA", (16, 8), "red")
        self.assertNotEqual(fingerprint(a)["exact"], fingerprint(b)["exact"])

    def test_partial_alpha_not_erased(self):
        a = Image.new("RGBA", (16, 16), (1, 2, 3, 1))
        b = Image.new("RGBA", (16, 16), (1, 2, 4, 1))
        self.assertNotEqual(fingerprint(a)["exact"], fingerprint(b)["exact"])

    def test_nonintegral_grid_rejected(self):
        c = Corpus()
        s = Sheet("bad", "mobile", "fixture", 17, 16, 16, 16)
        with self.assertRaises(ValueError):
            add_sheet(c, s, Image.new("RGBA", (17, 16)))
        self.assertFalse(c.sheets)

    def test_single_chapter_no_cross_chapter_edges(self):
        c = Corpus()
        sheet(c, "A", [tile(1), tile(2)])
        sheet(c, "A", [tile(2), tile(1)], entry=1)
        r = build_report(c, min_shared=2)
        self.assertFalse(r["edges"])
        self.assertEqual(r["summary"]["exact_cross_chapter_hashes"], 0)

    def test_canonical_content_retains_all_cell_provenance(self):
        c = Corpus()
        sheet(c, "A", [tile(1), tile(2)])
        sheet(c, "B", [tile(2), tile(1), tile(3)])
        r = build_report(c, min_shared=2)
        self.assertEqual(r["summary"]["exact_cross_chapter_hashes"], 2)
        self.assertEqual(r["summary"]["subset_superset_sheet_pairs"], 1)
        self.assertEqual(len(r["canonical_families"]), 1)
        t = next(t for t in r["canonical_tiles"] if len(t["occurrences"]) == 2)
        self.assertEqual(t["mobile_chapters"], ["A", "B"])
        self.assertIn("/cell/", t["occurrences"][0])

    def test_output_deterministic_even_when_inventory_order_changes(self):
        a, b = Corpus(), Corpus()
        sheet(a, "A", [tile(1), tile(2)])
        sheet(a, "B", [tile(2), tile(1)])
        sheet(b, "B", [tile(2), tile(1)])
        sheet(b, "A", [tile(1), tile(2)])
        self.assertEqual(json_text(build_report(a, min_shared=2)),
                         json_text(build_report(b, min_shared=2)))


class TestEvidenceAndProvenance(unittest.TestCase):
    def test_manual_override_outranks_statistics(self):
        auto = {"A": {"7": {"mc_id": 99, "variant": 0}}}
        override = {"entries": {"A": {"7": {"mc_id": 17, "variant": 2}}}}
        m = mapping_evidence("A", 7, 0, auto, override)
        self.assertTrue(m["manual_confirmed"])
        self.assertEqual(m["mc_id"], 17)
        self.assertTrue(m["manual_statistical_disagreement"])
        c = Corpus()
        sheet(c, "A", [tile(1), tile(2)], mapping=m)
        r = build_report(c, min_shared=2)
        self.assertEqual(r["summary"]["manual_statistical_disagreements"], 1)
        self.assertEqual(r["disagreements"][0]["action"], "retained_manual_answer")

    def test_palette_override_and_explicit_slot(self):
        override = {"entries": {"Prologue": {"7": {"mc_id": 17,
            "by_palette": {"1": {"mc_id": 18, "variant": 2}}}}}}
        self.assertEqual(mapping_evidence("Chapter1", 7, 1, {}, override,
                                          "Prologue")["mc_id"], 18)
        self.assertFalse(mapping_evidence("Chapter1", 7, 1, {}, override)["manual_confirmed"])

    def test_conflicting_manual_families_not_merged(self):
        c = Corpus()
        for chapter, mc in (("A", 17), ("B", 18)):
            m = mapping_evidence(chapter, 0, 0, {}, {"entries": {
                chapter: {"0": {"mc_id": mc}}}})
            sheet(c, chapter, [tile(1), tile(2)], mapping=m)
        r = build_report(c, min_shared=2)
        self.assertEqual(len(r["canonical_families"]), 2)
        self.assertFalse(r["edges"][0]["used_for_family_grouping"])
        self.assertTrue(any(d["kind"] == "exact_content_vs_manual_families" for d in r["disagreements"]))

    def test_numeric_fallback_cannot_seed_family(self):
        c = Corpus()
        for ch, seed in (("A", 1), ("B", 3)):
            sheet(c, ch, [tile(seed), tile(seed+1)], mapping=mapping_evidence(ch, 0, 0, {}, {}))
        r = build_report(c, min_shared=2)
        self.assertEqual(len(r["canonical_families"]), 2)
        self.assertTrue(all(not f["android_candidates"] for f in r["canonical_families"]))

    def test_current_lookup_selects_palette_statistics_without_mutating_evidence(self):
        data = {"A": {"7": {"mc_id": 17, "by_palette": {"1": {"mc_id": 99}}}}}
        m = mapping_evidence("A", 7, 1, data, {})
        self.assertEqual(m["mc_id"], 99)
        self.assertEqual(m["source"], "palette")
        self.assertEqual(m["stored_statistical_record"]["mc_id"], 17)
        self.assertEqual(m["stored_palette_candidate"]["mc_id"], 99)

    def test_all_reconstruction_grades(self):
        cases = [("mobile", "A", {}, Provenance.GENUINE_TARGET_CHAPTER),
                 ("mobile", "B", {}, Provenance.GENUINE_OTHER_MOBILE),
                 ("mobile", "B", {"repaletted": True}, Provenance.MOBILE_GEOMETRY_REPALETTED),
                 ("android", None, {}, Provenance.ANDROID_DERIVED),
                 (None, None, {"manual": True}, Provenance.MANUAL_RECONSTRUCTION),
                 (None, None, {}, Provenance.UNKNOWN)]
        for platform, ch, kw, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(reconstruction_grade(platform, ch, "A", **kw), expected)

    def test_future_methods_explicitly_not_started(self):
        r = build_report(Corpus())
        self.assertEqual(r["leave_one_out"]["status"], "NOT_REQUESTED")
        self.assertEqual(r["methods"]["map_context"], "NOT_REQUESTED")
        self.assertEqual(r["methods"]["palette_independent"], "COMPLETE")
        self.assertEqual(r["map_context_evidence"], [])


class TestInventoryAndCLI(unittest.TestCase):
    def test_synthetic_sp_end_to_end_existing_container_and_cpk_readers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "ChapterA.sp"
            source.write_bytes(scratchpad(mobile_files()))
            c = collect([(None, source)])
            self.assertEqual(len(c.sheets), 2)
            self.assertEqual(len(c.tiles), 4)
            self.assertEqual(c.sheets[0].metadata["palette"]["colors_rgb"][1], (255, 0, 0))
            self.assertFalse(c.warnings)

    def test_malformed_sp_is_reported_not_required_for_other_sources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a, b = root / "A.sp", root / "B.sp"
            a.write_bytes(b"truncated")
            b.write_bytes(scratchpad(mobile_files(False)))
            c = collect([(None, a), (None, b)])
            self.assertEqual(len(c.sheets), 1)
            self.assertTrue(any(w["stage"] == "mobile_source" for w in c.warnings))

    def test_existing_mobile_reader_and_native_missing_palette(self):
        for alternate in (True, False):
            c = Corpus()
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "ChapterA.sp"
                path.write_bytes(b"synthetic source identity")
                with patch("ffd.tileset_genealogy.inventory.parse_sp", return_value=mobile_files(alternate)):
                    inventory_mobile(c, path)
            self.assertEqual(len(c.sheets), 2 if alternate else 1)
            self.assertEqual(c.sheets[0].entry, 7)
            self.assertEqual(c.sheets[0].pack, 0)
            self.assertEqual(c.sheets[0].metadata["cell_count"], 2)
            self.assertTrue(c.sheets[0].metadata["palette"]["native"])
            self.assertIsNone(c.sheets[0].slot)
            self.assertEqual(c.tiles[0].cell, 0)

    def test_missing_pack_is_warning(self):
        c, files = Corpus(), mobile_files()
        del files["cpk0.dat"]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "A.sp"
            path.write_bytes(b"fixture")
            with patch("ffd.tileset_genealogy.inventory.parse_sp", return_value=files):
                inventory_mobile(c, path)
        self.assertFalse(c.sheets)
        self.assertTrue(any("missing cpk0" in w["message"] for w in c.warnings))

    def test_android_header_variant_usage_and_uncertain_identity(self):
        chunk = android_map()
        index = b"\0" * 4 + bytes([1, 1, 2, 1, 1, 42]) + struct.pack(">H", len(chunk))
        c = Corpus()
        inventory_android_maps(c, {"mpkh0.dat": index, "mpk0_0.dat": chunk})
        self.assertEqual(c.maps[0]["references"], [{"slot": 0, "mc_id": 17, "variant": 2}])
        self.assertIsNone(c.maps[0]["cross_platform_identity"])
        self.assertEqual(build_report(c)["map_context_evidence"], [])

    def test_cache_reuse_and_corruption_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            def run():
                c = Corpus()
                s = Sheet("s", "mobile", "fixture", 16, 16, 16, 16)
                add_sheet(c, s, tile(1), cache_dir=cache)
                return c
            first = run()
            with patch("ffd.tileset_genealogy.fingerprints.fingerprint", side_effect=AssertionError("cache miss")):
                second = run()
            self.assertEqual(first.tiles, second.tiles)
            next(cache.glob("*.json")).write_text("broken", encoding="utf-8")
            self.assertEqual(first.tiles, run().tiles)

    def test_source_collection_and_mapping_files_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data, android = root / "data", root / "android"
            data.mkdir(); android.mkdir()
            for n in ("cpk_to_mc.json", "cpk_to_mc_overrides.json", "custom_palettes.json", "mc_overrides.json"):
                (data / n).write_text("{}", encoding="utf-8")
            image = tile(1, 32)
            image.save(android / "mc17_0.png")
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            c = collect(android=android, data_dir=data)
            self.assertEqual(c.sheets[0].mc_id, 17)
            self.assertEqual(c.sheets[0].metadata["header_usage"], "not_observed_in_parsed_headers")
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})

    def test_cli_new_json_and_queries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            android = root / "android"
            android.mkdir()
            tile(1, 32).save(android / "mc17_0.png")
            out = root / "result.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["analyze", "--obb", str(android), "--out", str(out),
                    "--data-dir", str(root / "absent")]), 0)
                r = json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(main(["tile", "--input", str(out), "--id", r["canonical_tiles"][0]["id"]]), 0)
                self.assertEqual(main(["report", "--input", str(out)]), 0)
            self.assertTrue(out.with_suffix(".md").exists())
            before = out.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["analyze", "--obb", str(android), "--out", str(out)])
            self.assertEqual(before, out.read_bytes())

    def test_cli_refuses_mutating_source_collections(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for option in ("--out", "--cache-dir", "--review-dir"):
                with self.subTest(option=option):
                    argv = ["analyze", "--obb", str(root), "--out", str(root.parent / "new-report.json")]
                    if option == "--out":
                        argv[-1] = str(root / "danger.json")
                    else:
                        argv.extend([option, str(root / "danger")])
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        main(argv)
            self.assertFalse(list(root.iterdir()))

    def test_contact_sheets_headless(self):
        c = Corpus()
        sheet(c, "A", [tile(1), tile(2)])
        sheet(c, "B", [tile(2), tile(1)])
        with tempfile.TemporaryDirectory() as td:
            artifacts = contact_sheets(build_report(c, min_shared=2), c, Path(td))
            self.assertEqual(len(artifacts), 1)
            with Image.open(Path(td) / artifacts[0]["file"]) as image:
                self.assertEqual(image.size, (660, 430))

    def test_cli_markdown_uses_utf8_even_with_legacy_windows_environment(self):
        c = Corpus()
        sheet(c, "A", [tile(1), tile(2)])
        sheet(c, "B", [tile(2), tile(1)])
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "report.json"
            path.write_text(json_text(build_report(c, min_shared=2)), encoding="utf-8")
            script = Path(__file__).resolve().parents[1] / "tools/tileset_genealogy.py"
            run = subprocess.run([sys.executable, str(script), "report", "--input", str(path)],
                capture_output=True, env={**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"})
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("→", run.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
