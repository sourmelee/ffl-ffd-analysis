"""Synthetic palette-pattern evidence and preservation/ambiguity regressions."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.fingerprints import add_sheet, fingerprint
from ffd.tileset_genealogy.inventory import mapping_evidence
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import contact_sheets, json_text
from tests.test_tileset_genealogy import sheet, tile


def recolour(image):
    out = image.copy()
    out.putdata([(255-r, 255-g, 255-b, a) for r, g, b, a in image.getdata()])
    return out


def fixture(left=None, right=None, **right_args):
    c = Corpus()
    cells = [tile(i) for i in range(1, 5)]
    sheet(c, "A", left or cells)
    sheet(c, "B", right or [recolour(im) for im in cells], **right_args)
    return c


class TestPaletteFingerprints(unittest.TestCase):
    def test_bijective_recolour_preserves_topology_not_exact(self):
        a, b = fingerprint(tile(1)), fingerprint(recolour(tile(1)))
        self.assertEqual(a["topology"], b["topology"])
        self.assertEqual(a["alpha"], b["alpha"])
        self.assertNotEqual(a["exact"], b["exact"])
        self.assertNotEqual(a["topology_colors"], b["topology_colors"])

    def test_colour_permutation_is_not_luminance_rank(self):
        im = Image.new("RGBA", (16, 16), (0, 0, 0, 255))
        im.putpixel((3, 2), (255, 255, 255, 255))
        self.assertEqual(fingerprint(im)["topology"], fingerprint(recolour(im))["topology"])

    def test_opaque_alpha_alone_does_not_match_different_drawings(self):
        a, b = fingerprint(tile(1)), fingerprint(tile(2))
        self.assertEqual(a["alpha"], b["alpha"])
        self.assertNotEqual(a["topology"], b["topology"])

    def test_alpha_change_breaks_topology(self):
        a, b = tile(1), tile(1)
        pixel = list(b.getpixel((0, 0)))
        pixel[3] = 127
        b.putpixel((0, 0), tuple(pixel))
        self.assertNotEqual(fingerprint(a)["topology"], fingerprint(b)["topology"])

    def test_colour_collision_is_not_treated_as_bijection(self):
        a = tile(1)
        b = Image.new("RGBA", (16, 16), a.getpixel((0, 0)))
        self.assertNotEqual(fingerprint(a)["topology"], fingerprint(b)["topology"])

    def test_redraw_and_flip_do_not_become_recolours(self):
        a = tile(1)
        b = a.copy()
        b.putpixel((4, 4), (33, 22, 11, 255))
        self.assertNotEqual(fingerprint(a)["topology"], fingerprint(b)["topology"])
        self.assertNotEqual(fingerprint(a)["topology"], fingerprint(a.transpose(Image.Transpose.FLIP_LEFT_RIGHT))["topology"])

    def test_transparent_rgb_does_not_change_any_identity(self):
        self.assertEqual(fingerprint(Image.new("RGBA", (16, 16), (1, 2, 3, 0))),
                         fingerprint(Image.new("RGBA", (16, 16), (255, 0, 33, 0))))

    def test_topology_preserves_dimensions(self):
        self.assertNotEqual(fingerprint(Image.new("RGBA", (8, 16), "red"))["topology"],
                            fingerprint(Image.new("RGBA", (16, 8), "red"))["topology"])


class TestPaletteRelationships(unittest.TestCase):
    def test_palette_revision_and_exact_pixel_classes_kept_separate(self):
        report = build_report(fixture())
        self.assertEqual(len(report["canonical_tiles"]), 8)
        self.assertEqual(len(report["canonical_geometries"]), 4)
        self.assertEqual(len(report["canonical_families"]), 2)
        edge = report["palette_relationships"][0]
        self.assertEqual(edge["relation"], "palette_only_revision_candidate")
        self.assertEqual(edge["confidence"], "MEDIUM")
        self.assertFalse(edge["used_for_family_grouping"])
        self.assertEqual(report["summary"]["palette_only_mobile_pixel_classes"], 8)
        self.assertTrue(all(t["mobile_match"] == "PALETTE_MOBILE" for t in report["canonical_tiles"]))
        self.assertTrue(all(t["mobile_match_confidence"] == "MEDIUM" for t in report["canonical_tiles"]))

    def test_reordered_palette_cells_recognized(self):
        original = [tile(i) for i in range(1, 5)]
        report = build_report(fixture(right=[recolour(im) for im in reversed(original)]))
        matches = report["palette_relationships"][0]["matches"]
        self.assertTrue(all(m["reordered"] for m in matches))
        self.assertEqual(sorted((m["source_cells"][0], m["destination_cells"][0]) for m in matches),
                         [(0, 3), (1, 2), (2, 1), (3, 0)])

    def test_palette_subset_and_superset(self):
        original = [tile(i) for i in range(1, 6)]
        report = build_report(fixture(left=original[:4], right=[recolour(im) for im in original]))
        self.assertEqual(report["palette_relationships"][0]["relation"], "palette_subset_candidate")
        report = build_report(fixture(left=original, right=[recolour(im) for im in original[:4]]))
        self.assertEqual(report["palette_relationships"][0]["relation"], "palette_superset_candidate")

    def test_exact_match_outranks_other_recolour_candidates(self):
        c = fixture()
        sheet(c, "C", [tile(i) for i in range(1, 5)])
        r = build_report(c)
        by_id = {s.id: s for s in c.sheets}
        a_keys = {t.exact for t in c.tiles if by_id[t.sheet_id].chapter == "A"}
        self.assertTrue(all(t["mobile_match"] == "EXACT_MOBILE" for t in r["canonical_tiles"]
                            if t["exact_rgba_sha256"] in a_keys))
        self.assertEqual(r["summary"]["palette_only_mobile_pixel_classes"], 4)

    def test_identical_sheets_do_not_gain_redundant_recolour_edges(self):
        cells = [tile(i) for i in range(1, 5)]
        r = build_report(fixture(left=cells, right=cells))
        self.assertFalse(r["palette_relationships"])
        self.assertEqual(r["summary"]["palette_only_mobile_occurrences"], 0)

    def test_duplicate_cells_remain_ambiguous_with_consistent_palette(self):
        cells = [tile(i) for i in range(1, 5)] + [tile(1)]
        r = build_report(fixture(left=cells, right=[recolour(im) for im in cells]))
        edge = r["palette_relationships"][0]
        self.assertEqual(edge["global_color_mapping"]["status"], "consistent_on_all_shared_topologies")
        self.assertEqual(edge["ambiguous_recolour_groups"], 1)
        duplicate = next(m for m in edge["matches"] if len(m["source_cells"]) > 1)
        self.assertEqual(duplicate["occurrence_identity"], "AMBIGUOUS")
        self.assertFalse(duplicate["reordered"])

    def test_same_shape_different_colours_within_sheet_not_forced(self):
        cells = [tile(i) for i in range(1, 5)] + [recolour(tile(1))]
        r = build_report(fixture(left=cells, right=[recolour(im) for im in cells]))
        edge = r["palette_relationships"][0]
        self.assertEqual(edge["global_color_mapping"]["status"], "incomplete")
        self.assertNotEqual(edge["relation"], "palette_only_revision_candidate")

    def test_local_recolour_matches_can_conflict_globally(self):
        # Every tile shares the same source background, while target backgrounds
        # differ. Per-tile partitions agree; a single sheet palette cannot exist.
        left, right = [], []
        for seed in range(1, 5):
            a = Image.new("RGBA", (16, 16), (10, 20, 30, 255))
            a.putpixel((seed, 0), (seed, 200, 33, 255))
            b = Image.new("RGBA", (16, 16), (40+seed, 50, 60, 255))
            b.putpixel((seed, 0), (100+seed, 220, 44, 255))
            left.append(a); right.append(b)
        edge = build_report(fixture(left=left, right=right))["palette_relationships"][0]
        self.assertEqual(edge["global_color_mapping"]["status"], "conflicting")
        self.assertGreater(edge["global_color_mapping"]["conflict_count"], 0)
        self.assertEqual(edge["confidence"], "LOW")
        self.assertNotEqual(edge["relation"], "palette_only_revision_candidate")

    def test_duplicate_grass_does_not_inflate_support(self):
        c = fixture(left=[tile(1)] * 50, right=[recolour(tile(1))] * 50)
        self.assertFalse(build_report(c)["palette_relationships"])

    def test_same_chapter_palettes_do_not_count_as_cross_chapter_donors(self):
        c = Corpus()
        cells = [tile(i) for i in range(1, 5)]
        sheet(c, "A", cells)
        sheet(c, "A", [recolour(im) for im in cells], palette=1)
        r = build_report(c)
        self.assertFalse(r["palette_relationships"])
        self.assertEqual(r["summary"]["palette_only_mobile_occurrences"], 0)

    def test_manual_conflict_is_reported_and_not_merged(self):
        c = Corpus()
        for ch, mc in (("A", 17), ("B", 18)):
            mapping = mapping_evidence(ch, 0, 0, {}, {"entries": {ch: {"0": {"mc_id": mc}}}})
            cells = [tile(i) for i in range(1, 5)]
            sheet(c, ch, cells if ch == "A" else [recolour(im) for im in cells], mapping=mapping)
        r = build_report(c)
        self.assertEqual(len(r["canonical_families"]), 2)
        self.assertTrue(r["palette_relationships"][0]["manual_family_conflict"])
        self.assertEqual(r["summary"]["palette_manual_family_conflicts"], 1)
        self.assertTrue(all(link["confidence"] == "HIGH" for link in r["android_family_links"]))

    def test_exact_only_escape_hatch_preserves_exact_graph(self):
        c = fixture()
        with_palette = build_report(c)
        exact_only = build_report(c, palette_independent=False)
        self.assertEqual(with_palette["edges"], exact_only["edges"])
        self.assertEqual(with_palette["canonical_families"], exact_only["canonical_families"])
        self.assertEqual(exact_only["methods"]["palette_independent"], "NOT STARTED")
        self.assertEqual(with_palette["methods"]["fuzzy"], "NOT_REQUESTED")
        self.assertEqual(with_palette["methods"]["map_context"], "NOT_REQUESTED")


class TestNativePaletteEvidence(unittest.TestCase):
    def test_palette_table_survival_order_and_manual_origin(self):
        c = fixture()
        colors = [[255, 0, 255], [10, 20, 30], [40, 50, 60]]
        c.sheets[0].metadata["palette"] = {"native": True, "colors_rgb": colors}
        c.sheets[1].metadata["palette"] = {"native": True, "colors_rgb": list(reversed(colors))}
        s = sheet(c, "C", [tile(i) for i in range(1, 5)])
        s.metadata["palette"] = {"native": True, "colors_rgb": colors}
        c.manual_evidence = {"custom_palettes.json": {"entries": {"MissingChapter": {
            "7": {"palettes": [{"colors": colors, "note": "manually authored"}]}}}}}
        r = build_report(c)
        self.assertEqual(len(r["native_palette_groups"]), 2)
        self.assertEqual(r["summary"]["native_palette_tables_surviving_other_chapters"], 1)
        self.assertEqual(len(r["native_palette_reorderings"]), 1)
        custom = r["custom_palette_native_comparisons"][0]
        self.assertEqual(custom["origin"], "MANUAL_RECONSTRUCTION")
        self.assertFalse(custom["origin_reclassified"])
        self.assertFalse(custom["target_chapter_shipping_implied"])
        self.assertEqual(len(custom["native_exact_tables"]), 2)

    def test_non_native_palette_never_becomes_native_evidence(self):
        c = fixture()
        c.sheets[0].metadata["palette"] = {"native": False, "colors_rgb": [[1, 2, 3]]}
        self.assertFalse(build_report(c)["native_palette_groups"])

    def test_cached_and_uncached_fingerprints_are_identical(self):
        with tempfile.TemporaryDirectory() as td:
            results = []
            for _ in range(2):
                c = Corpus()
                s = Sheet("mobile/A", "mobile", "fixture", 16, 16, 16, 16, chapter="A")
                add_sheet(c, s, tile(1), cache_dir=Path(td))
                results.append((json_text(build_report(c)), c.topology_colors))
            self.assertEqual(results[0], results[1])

    def test_input_order_determinism(self):
        c = fixture()
        a = json_text(build_report(c))
        c.sheets.reverse(); c.tiles.reverse()
        self.assertEqual(a, json_text(build_report(c)))

    def test_palette_analysis_does_not_mutate_manual_records(self):
        c = fixture()
        c.manual_evidence = {"custom_palettes.json": {"entries": {}}, "cpk_to_mc_overrides.json": {"entries": {}}}
        before = copy.deepcopy(c.manual_evidence)
        build_report(c)
        self.assertEqual(c.manual_evidence, before)

    def test_palette_review_material_is_optional_and_headless(self):
        c = fixture()
        with tempfile.TemporaryDirectory() as td:
            artifacts = contact_sheets(build_report(c), c, Path(td), limit=2)
            palette = [a for a in artifacts if a["kind"] == "palette_tile_review"]
            self.assertEqual(len(palette), 1)
            with Image.open(Path(td) / palette[0]["file"]) as im:
                self.assertEqual(im.width, 780)
            self.assertTrue((Path(td) / "index.json").exists())


if __name__ == "__main__":
    unittest.main()
