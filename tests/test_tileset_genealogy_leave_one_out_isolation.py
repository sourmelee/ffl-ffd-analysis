"""Adversarial donor-isolation checks, using no retail source material."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import unittest

from PIL import Image

from ffd.tileset_genealogy.leave_one_out import simulate_chapter
from ffd.tileset_genealogy.model import Corpus, record
from tests.test_tileset_genealogy import sheet, tile
from tests.test_tileset_genealogy_palette import recolour


class ForbiddenEvidence(dict):
    """Fail at the first attempt to read human/full-corpus evidence."""

    def _forbidden(self, *args, **kwargs):
        raise AssertionError("Leave-one-out consulted excluded manual evidence")

    __getitem__ = get = items = keys = values = __iter__ = __len__ = _forbidden
    __contains__ = _forbidden


def isolated_sheet(corpus, chapter, cells, *, palette=0, entry=0,
                   native_colors=None):
    """Give every historical source an explicit independent file identity."""
    result = sheet(corpus, chapter, cells, palette=palette, entry=entry)
    result.source = str(Path(__file__).resolve().parent / "synthetic-absent" /
                        (chapter + ".sp"))
    if not any(source["chapter"] == chapter for source in corpus.sources):
        corpus.sources.append({"role": "mobile", "chapter": chapter,
            "path": result.source, "kind": "file",
            "sha256": hashlib.sha256(chapter.encode("utf-8")).hexdigest()})
    if native_colors is not None:
        colors = [list(color) for color in native_colors]
        result.metadata["palette"] = {"native": True, "index": palette,
            "color_count": len(colors), "colors_rgb": colors,
            "ordered_sha256": hashlib.sha256(bytes(
                channel for color in colors for channel in color)).hexdigest()}
    return result


class TestLeaveOneOutDonorIsolation(unittest.TestCase):
    def assert_counts(self, result, *, total, exact=0, geometry=0,
                      android=0, unresolved=0):
        expected = {"unique_visible_tiles": total, "exact_other_mobile": exact,
            "mobile_geometry_repaletted": geometry, "android_derived": android,
            "unresolved": unresolved}
        for key, value in expected.items():
            self.assertEqual(result["summary"][key], value, key)
        self.assertEqual(exact + geometry + android + unresolved, total)

    def assert_no_excluded_donors(self, corpus, result):
        sheets = {source.id: source for source in corpus.sheets}
        occurrences = {occurrence.id: occurrence for occurrence in corpus.tiles}
        excluded = set(result["excluded_chapters"])
        self.assertIn(result["target_chapter"], excluded)
        for group in result["donor_groups"].values():
            for occurrence_id in group["occurrences"]:
                source = sheets[occurrences[occurrence_id].sheet_id]
                self.assertEqual(source.platform, "mobile")
                self.assertNotIn(source.chapter, excluded)

    def test_target_only_multiple_palettes_never_donate_to_each_other(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)], palette=0)
        isolated_sheet(corpus, "Target", [recolour(tile(1))], palette=1)
        isolated_sheet(corpus, "Other", [tile(2)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=2, unresolved=2)
        self.assertTrue(all(row["provenance"] == "UNKNOWN"
                            for row in result["tiles"]))
        self.assert_no_excluded_donors(corpus, result)

    def test_target_only_drawing_does_not_match_an_opaque_alpha_mask(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)])
        isolated_sheet(corpus, "Other", [tile(2)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, unresolved=1)
        self.assert_no_excluded_donors(corpus, result)

    def test_manual_and_custom_evidence_are_not_even_read(self):
        corpus = Corpus()
        target = isolated_sheet(corpus, "Target", [tile(1)])
        isolated_sheet(corpus, "Other", [tile(2)])
        target.metadata["android_mapping"] = ForbiddenEvidence()
        target.metadata["custom_palettes"] = ForbiddenEvidence()
        target.metadata["saved_builds"] = ForbiddenEvidence()
        corpus.manual_evidence = ForbiddenEvidence()
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, unresolved=1)

    def test_poisoning_family_and_manual_metadata_cannot_change_evaluation(self):
        corpus = Corpus()
        target = isolated_sheet(corpus, "Target", [tile(1), tile(2)])
        donor = isolated_sheet(corpus, "Other", [tile(1)])
        before = simulate_chapter(corpus, "Target")
        corpus.manual_evidence = {"canonical_families": [{
            "mobile_sheets": [target.id, donor.id], "confidence": "HIGH"}],
            "custom_palettes.json": {"entries": {"Target": {"0": {
                "palettes": [{"colors": [[1, 2, 3]]}]}}}},
            "cpk_to_mc_overrides.json": {"Target": {"0": {"mc_id": 17}}}}
        for source in corpus.sheets:
            source.metadata["android_mapping"] = {"mc_id": 17,
                "manual_confirmed": True, "evidence_type": "manual_override"}
            source.metadata["cell_map"] = {"1": 0}
        self.assertEqual(simulate_chapter(corpus, "Target"), before)

    def test_renamed_identical_source_is_excluded_by_file_hash(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)])
        isolated_sheet(corpus, "RenamedCopy", [tile(1)])
        isolated_sheet(corpus, "Other", [tile(2)])
        corpus.sources[1]["sha256"] = corpus.sources[0]["sha256"]
        result = simulate_chapter(corpus, "Target")
        self.assertIn("RenamedCopy", result["excluded_chapters"])
        self.assert_counts(result, total=1, unresolved=1)
        self.assert_no_excluded_donors(corpus, result)

    def test_same_source_path_is_excluded_even_with_different_reported_hash(self):
        corpus = Corpus()
        target = isolated_sheet(corpus, "Target", [tile(1)])
        alias = isolated_sheet(corpus, "PathAlias", [tile(1)])
        isolated_sheet(corpus, "Other", [tile(2)])
        alias.source = target.source
        corpus.sources[1]["path"] = corpus.sources[0]["path"]
        result = simulate_chapter(corpus, "Target")
        self.assertIn("PathAlias", result["excluded_chapters"])
        self.assert_counts(result, total=1, unresolved=1)
        self.assert_no_excluded_donors(corpus, result)

    def test_source_alias_exclusion_is_transitive(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)])
        isolated_sheet(corpus, "HashAlias", [tile(1)])
        path_alias = isolated_sheet(corpus, "PathAlias", [tile(1)])
        isolated_sheet(corpus, "Other", [tile(2)])
        corpus.sources[1]["sha256"] = corpus.sources[0]["sha256"]
        corpus.sources[2]["path"] = corpus.sources[1]["path"]
        path_alias.source = corpus.sources[1]["path"]
        result = simulate_chapter(corpus, "Target")
        self.assertEqual(set(result["excluded_chapters"]),
                         {"Target", "HashAlias", "PathAlias"})
        self.assert_counts(result, total=1, unresolved=1)
        self.assert_no_excluded_donors(corpus, result)

    def test_exact_material_beats_more_numerous_recolour_alternatives(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)])
        exact = isolated_sheet(corpus, "Exact", [tile(1)])
        isolated_sheet(corpus, "Recolour", [recolour(tile(1))] * 8)
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, exact=1)
        row = result["tiles"][0]
        self.assertEqual(row["provenance"], "GENUINE_OTHER_MOBILE")
        group = result["donor_groups"][row["donor_group"]]
        self.assertEqual(group["occurrences"], [exact.id + "/cell/0"])
        self.assert_no_excluded_donors(corpus, result)

    def test_duplicate_donor_cells_remain_complete_alternatives(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)] * 3)
        donor = isolated_sheet(corpus, "Other", [tile(1), tile(2), tile(1)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, exact=1)
        self.assertEqual(len(result["tiles"]), 1)
        row = result["tiles"][0]
        group = result["donor_groups"][row["donor_group"]]
        self.assertEqual(group["occurrences"],
            [donor.id + "/cell/0", donor.id + "/cell/2"])
        self.assert_no_excluded_donors(corpus, result)

    def test_recolour_material_is_not_graded_as_exact_mobile(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1)])
        isolated_sheet(corpus, "Other", [recolour(tile(1))])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, geometry=1)
        self.assertEqual(result["tiles"][0]["provenance"],
                         "MOBILE_GEOMETRY_REPALETTED")
        self.assert_no_excluded_donors(corpus, result)

    def test_native_palette_table_survival_cannot_upgrade_geometry_to_exact(self):
        corpus = Corpus()
        colors = [(1, 3, 30), (250, 241, 1), (254, 252, 225), (5, 14, 254)]
        isolated_sheet(corpus, "Target", [tile(1)], native_colors=colors)
        isolated_sheet(corpus, "Other", [recolour(tile(1))], native_colors=colors)
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, geometry=1)
        self.assertEqual(result["summary"]["native_palettes_found_elsewhere"], 1)
        self.assertEqual(result["palettes"][0]["status"], "GENUINE_OTHER_MOBILE_TABLE")
        self.assertEqual([row["chapter"] for row in result["palettes"][0]["donors"]],
                         ["Other"])
        self.assert_no_excluded_donors(corpus, result)

    def test_target_native_palette_tables_cannot_be_own_donors(self):
        corpus = Corpus()
        colors = [(1, 3, 30), (250, 241, 1), (254, 252, 225), (5, 14, 254)]
        isolated_sheet(corpus, "Target", [tile(1)], palette=0,
                       native_colors=colors)
        isolated_sheet(corpus, "Target", [recolour(tile(1))], palette=1,
                       native_colors=colors)
        isolated_sheet(corpus, "Other", [tile(2)],
                       native_colors=[(2, 6, 30), (250, 241, 2)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=2, unresolved=2)
        self.assertEqual(result["summary"]["unique_native_palette_tables"], 1)
        self.assertEqual(result["summary"]["native_palettes_found_elsewhere"], 0)
        self.assertEqual(result["summary"]["native_palettes_without_surviving_table"], 1)
        self.assertEqual(result["palettes"][0]["status"], "NO_SURVIVING_NATIVE_TABLE")
        self.assertFalse(result["palettes"][0]["donors"])
        self.assert_no_excluded_donors(corpus, result)

    def test_reordered_palette_table_requires_explicit_order_reconstruction(self):
        corpus = Corpus()
        colors = [(1, 3, 30), (250, 241, 1), (254, 252, 225), (5, 14, 254)]
        isolated_sheet(corpus, "Target", [tile(1)], native_colors=colors)
        isolated_sheet(corpus, "Other", [recolour(tile(1))],
                       native_colors=list(reversed(colors)))
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, geometry=1)
        self.assertEqual(result["summary"]["native_palettes_found_elsewhere"], 0)
        self.assertEqual(result["summary"]["native_palettes_requiring_order_reconstruction"], 1)
        self.assertEqual(result["palettes"][0]["status"],
                         "GENUINE_COLORS_ORDER_REQUIRES_RECONSTRUCTION")
        self.assertFalse(result["palettes"][0]["target_index_compatibility_established"])

    def test_cached_palette_hash_cannot_disguise_different_native_tables(self):
        corpus = Corpus()
        target = isolated_sheet(corpus, "Target", [tile(1)],
            native_colors=[(1, 3, 30), (250, 241, 1)])
        donor = isolated_sheet(corpus, "Other", [tile(2)],
            native_colors=[(2, 6, 30), (250, 241, 2)])
        donor.metadata["palette"]["ordered_sha256"] = target.metadata["palette"]["ordered_sha256"]
        result = simulate_chapter(corpus, "Target")
        self.assertEqual(result["summary"]["native_palettes_found_elsewhere"], 0)
        self.assertEqual(result["summary"]["native_palettes_without_surviving_table"], 1)

    def test_authored_palette_is_not_a_native_table_donor(self):
        corpus = Corpus()
        colors = [(1, 3, 30), (250, 241, 1), (254, 252, 225), (5, 14, 254)]
        isolated_sheet(corpus, "Target", [tile(1)], native_colors=colors)
        donor = isolated_sheet(corpus, "Other", [recolour(tile(1))], native_colors=colors)
        donor.metadata["palette"]["native"] = False
        result = simulate_chapter(corpus, "Target")
        self.assertEqual(result["summary"]["native_palettes_found_elsewhere"], 0)
        self.assertEqual(result["summary"]["native_palettes_without_surviving_table"], 1)

    def test_flat_recolour_does_not_establish_geometry_identity(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [Image.new("RGBA", (16, 16), "red")])
        isolated_sheet(corpus, "Other", [Image.new("RGBA", (16, 16), "blue")])
        self.assert_counts(simulate_chapter(corpus, "Target"), total=1, unresolved=1)

    def test_transparent_cells_do_not_inflate_unique_material_totals(self):
        corpus = Corpus()
        transparent = Image.new("RGBA", (16, 16), (11, 22, 33, 0))
        isolated_sheet(corpus, "Target", [transparent] * 8 + [tile(1)] * 3)
        isolated_sheet(corpus, "Other", [transparent, tile(2)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=1, unresolved=1)

    def test_target_only_collection_has_no_native_donors(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1), tile(2)])
        result = simulate_chapter(corpus, "Target")
        self.assert_counts(result, total=2, unresolved=2)
        self.assertFalse(result["donor_groups"])

    def test_input_order_does_not_change_results(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1), tile(2), tile(3)])
        isolated_sheet(corpus, "OtherA", [tile(2), tile(1), tile(1)])
        isolated_sheet(corpus, "OtherB", [recolour(tile(3))])
        original = simulate_chapter(corpus, "Target")
        corpus.sheets.reverse()
        corpus.tiles.reverse()
        corpus.sources.reverse()
        corpus.topology_colors = dict(reversed(list(corpus.topology_colors.items())))
        self.assertEqual(simulate_chapter(corpus, "Target"), original)

    def test_original_corpus_is_not_mutated(self):
        corpus = Corpus()
        isolated_sheet(corpus, "Target", [tile(1), tile(2)],
                       native_colors=[(1, 3, 30), (250, 241, 1),
                                      (2, 6, 30), (250, 241, 2)])
        isolated_sheet(corpus, "Other", [tile(1), recolour(tile(2))])
        before = copy.deepcopy({"sheets": [record(s) for s in corpus.sheets],
            "tiles": [record(t) for t in corpus.tiles], "sources": corpus.sources,
            "chapters": corpus.chapters, "maps": corpus.maps,
            "warnings": corpus.warnings, "manual_evidence": corpus.manual_evidence,
            "topology_colors": corpus.topology_colors})
        image_pixels = {key: image.tobytes() for key, image in corpus.images.items()}
        simulate_chapter(corpus, "Target")
        after = {"sheets": [record(s) for s in corpus.sheets],
            "tiles": [record(t) for t in corpus.tiles], "sources": corpus.sources,
            "chapters": corpus.chapters, "maps": corpus.maps,
            "warnings": corpus.warnings, "manual_evidence": corpus.manual_evidence,
            "topology_colors": corpus.topology_colors}
        self.assertEqual(after, before)
        self.assertEqual({key: image.tobytes() for key, image in corpus.images.items()},
                         image_pixels)


if __name__ == "__main__":
    unittest.main()
