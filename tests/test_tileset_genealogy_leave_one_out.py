"""Android-derived evaluation, report/CLI integration, and held-out edge cases."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.leave_one_out import (
    ANDROID_PROJECTION, build_android_index, build_donor_index,
    build_leave_one_out_report, simulate_chapter,
)
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import json_text, markdown_summary
from tests.test_tileset_genealogy import mobile_files, scratchpad, sheet, tile
from tests.test_tileset_genealogy_palette import recolour
from tools.tileset_genealogy import main


def android_sheet(corpus, image, *, mc=17, keep_image=True):
    native = image.resize((image.width*2, image.height*2), Image.Resampling.NEAREST)
    s = Sheet(f"android/mc/{mc}/variant/0", "android", "synthetic Android",
              native.width, native.height, 32, 32, mc_id=mc, variant=0)
    add_sheet(corpus, s, native, keep_image=keep_image)
    return s


class TestAndroidDerivedCoverage(unittest.TestCase):
    def test_projected_exact_pixels_stay_android_derived(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(1))
        r = simulate_chapter(c, "Target", android_index=build_android_index(c))
        self.assertEqual(r["summary"]["android_derived"], 1)
        self.assertEqual(r["summary"]["exact_other_mobile"], 0)
        self.assertEqual(r["tiles"][0]["provenance"], "ANDROID_DERIVED")
        self.assertEqual(r["tiles"][0]["method"], "ANDROID_PROJECTED_PIXELS")
        group = next(iter(r["donor_groups"].values()))
        self.assertEqual(group["projection"], ANDROID_PROJECTION)
        self.assertTrue(all(s.startswith("android/") for s in group["occurrences"]))

    def test_android_never_enters_mobile_native_index(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(1))
        donors = build_donor_index(c, "Target")
        self.assertFalse(donors.sheets)
        self.assertFalse(donors.exact)
        self.assertFalse(donors.topology)

    def test_mobile_exact_precedes_android(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        sheet(c, "Other", [tile(1)])
        android_sheet(c, tile(1))
        r = simulate_chapter(c, "Target", android_index=build_android_index(c))
        self.assertEqual(r["tiles"][0]["provenance"], "GENUINE_OTHER_MOBILE")
        self.assertEqual(r["summary"]["android_derived"], 0)

    def test_mobile_geometry_precedes_android_exact_projection(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        sheet(c, "Other", [recolour(tile(1))])
        android_sheet(c, tile(1))
        r = simulate_chapter(c, "Target", android_index=build_android_index(c))
        self.assertEqual(r["tiles"][0]["provenance"], "MOBILE_GEOMETRY_REPALETTED")
        self.assertTrue(r["tiles"][0]["requires_palette_application_or_reconstruction"])
        self.assertEqual(r["summary"]["android_derived"], 0)

    def test_projected_geometry_requires_palette_work(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, recolour(tile(1)))
        r = simulate_chapter(c, "Target", android_index=build_android_index(c))
        self.assertEqual(r["summary"]["android_recolour_projection_candidates"], 1)
        self.assertEqual(r["tiles"][0]["provenance"], "ANDROID_DERIVED")
        self.assertTrue(r["tiles"][0]["requires_palette_application_or_reconstruction"])

    def test_android_redraw_is_unresolved_without_fuzzy_matcher(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(2))
        r = simulate_chapter(c, "Target", android_index=build_android_index(c))
        self.assertEqual(r["summary"]["unresolved"], 1)

    def test_unavailable_android_image_is_explicit_partial_assessment(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(1), keep_image=False)
        r = build_leave_one_out_report(c)
        self.assertEqual(r["leave_one_out"]["results"][0]["android_assessment"], "PARTIAL_PROJECTED_REFERENCE")
        self.assertEqual(len(r["android_projection"]["unavailable_sheets"]), 1)
        self.assertEqual(r["leave_one_out"]["results"][0]["summary"]["unresolved"], 1)

    def test_projection_never_reads_mobile_image_pixels(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(1))
        class Guard(dict):
            def get(self, key, default=None):
                if key.startswith("mobile/"):
                    raise AssertionError("Target image leaked into projection")
                return super().get(key, default)
        c.images = Guard(c.images)
        self.assertEqual(build_android_index(c).assessed_cells, 1)

    def test_disabling_projection_does_not_claim_android_assessed(self):
        c = Corpus()
        sheet(c, "Target", [tile(1)])
        android_sheet(c, tile(1))
        r = build_leave_one_out_report(c, include_android=False)
        self.assertFalse(r["android_projection"]["enabled"])
        self.assertEqual(r["leave_one_out"]["results"][0]["android_assessment"], "NOT_ASSESSED")
        self.assertEqual(r["leave_one_out"]["results"][0]["summary"]["unresolved"], 1)


class TestHeldOutReportAndCLI(unittest.TestCase):
    def test_all_folds_and_selected_target(self):
        c = Corpus()
        sheet(c, "A", [tile(1)])
        sheet(c, "B", [tile(1), tile(2)])
        all_folds = build_leave_one_out_report(c, include_android=False)
        self.assertEqual([r["target_chapter"] for r in all_folds["leave_one_out"]["results"]], ["A", "B"])
        self.assertEqual(all_folds["summary"]["target_tile_classes_across_folds"], 3)
        selected = build_leave_one_out_report(c, ["B", "B"], include_android=False)
        self.assertEqual(selected["summary"]["chapters_evaluated"], 1)
        self.assertEqual(selected["leave_one_out"]["results"][0]["target_chapter"], "B")

    def test_unknown_or_genuinely_missing_target_is_not_invented(self):
        c = Corpus()
        sheet(c, "A", [tile(1)])
        with self.assertRaises(ValueError):
            build_leave_one_out_report(c, ["MissingChapter"])
        with self.assertRaises(ValueError):
            simulate_chapter(c, "MissingChapter")

    def test_no_mobile_sources_fails_clearly(self):
        c = Corpus()
        android_sheet(c, tile(1))
        with self.assertRaises(ValueError):
            build_leave_one_out_report(c)

    def test_blank_target_has_zero_visible_denominator(self):
        c = Corpus()
        sheet(c, "Target", [Image.new("RGBA", (16, 16))])
        r = simulate_chapter(c, "Target")
        self.assertEqual(r["summary"]["unique_visible_tiles"], 0)
        self.assertEqual(r["summary"]["transparent_cell_occurrences_excluded"], 1)
        self.assertFalse(r["tiles"])

    def test_report_is_deterministic_and_keeps_manual_graph_out(self):
        c = Corpus()
        sheet(c, "A", [tile(1)])
        sheet(c, "B", [recolour(tile(1))])
        c.manual_evidence = {"secret_manual_target_recipe": "not donor evidence"}
        a = build_leave_one_out_report(c, include_android=False)
        c.sheets.reverse(); c.tiles.reverse()
        self.assertEqual(json_text(a), json_text(build_leave_one_out_report(c, include_android=False)))
        self.assertNotIn("existing_evidence", a)
        self.assertNotIn("canonical_families", a)
        self.assertNotIn("secret_manual_target_recipe", json_text(a))
        self.assertIn("Exact other Mobile", markdown_summary(a))

    def test_cli_synthetic_scratchpads_and_report_subcommand(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source_dir = root / "scratchpads"
            source_dir.mkdir()
            (source_dir / "A.sp").write_bytes(scratchpad(mobile_files(True)))
            (source_dir / "B.sp").write_bytes(scratchpad(mobile_files(False)))
            out = root / "heldout.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["leave-one-out", "--sp-dir", str(source_dir),
                    "--chapter", "A", "--mobile-only", "--out", str(out)]), 0)
                self.assertEqual(main(["report", "--input", str(out)]), 0)
            r = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(r["mode"], "leave-one-out")
            self.assertEqual(r["summary"]["chapters_evaluated"], 1)
            self.assertEqual(r["leave_one_out"]["results"][0]["target_chapter"], "A")
            self.assertEqual(r["leave_one_out"]["results"][0]["donor_chapters"], ["B"])
            self.assertTrue(out.with_suffix(".md").exists())

    def test_cli_existing_output_stays_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "A.sp"
            source.write_bytes(scratchpad(mobile_files(False)))
            out = root / "heldout.json"
            out.write_bytes(b"existing user output")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["leave-one-out", "--sp", str(source), "--out", str(out)])
            self.assertEqual(out.read_bytes(), b"existing user output")


if __name__ == "__main__":
    unittest.main()
