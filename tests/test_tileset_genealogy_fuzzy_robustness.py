"""Adversarial fuzzy evidence checks using small, retail-free drawings.

These tests intentionally keep fuzzy evidence outside the exact/palette graph
and the independently constructed held-out donor indexes.
"""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.fingerprints import add_sheet, fingerprint
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.fuzzy_descriptors import CandidateIndex, describe, similarity
from ffd.tileset_genealogy.leave_one_out import build_leave_one_out_report
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import json_text
from tests.test_tileset_genealogy import sheet


def drawing():
    """Repeated coloured regions, with many true boundaries and no noise."""
    colours = [(24, 40, 56, 255), (80, 112, 144, 255),
               (160, 192, 224, 255), (220, 176, 96, 255)]
    image = Image.new("RGBA", (16, 16))
    image.putdata([colours[((x // 4) + (y // 4) * 3) % len(colours)]
                   for y in range(16) for x in range(16)])
    return image


def redraw(image=None, *, at=(1, 1), colour=(100, 130, 170, 255)):
    changed = (image if image is not None else drawing()).copy()
    changed.putpixel(at, colour)
    return changed


def recolour(image):
    result = image.copy()
    result.putdata([(255-r, 255-g, 255-b, a)
                    for r, g, b, a in image.getdata()])
    return result


def corpus_pair(left=None, right=None, *, duplicates=1):
    corpus = Corpus()
    sheet(corpus, "A", [left if left is not None else drawing()] * duplicates)
    sheet(corpus, "B", [right if right is not None else redraw()] * duplicates)
    return corpus


def query_for(report, chapter):
    return next(query for query in report["unresolved_queries"]
                if query["chapter"] == chapter)


def candidates_for(report, query, platform="mobile"):
    selected = set(query[platform + "_candidates"])
    return [candidate for candidate in report["fuzzy_candidates"]
            if candidate["id"] in selected]


def android_sheet(corpus, image):
    enlarged = image.resize((32, 32), Image.Resampling.NEAREST)
    occurrence = Sheet("android/mc/17/variant/0", "android", "synthetic",
                       32, 32, 32, 32, mc_id=17, variant=0)
    add_sheet(corpus, occurrence, enlarged, keep_image=True)
    return occurrence


class TestFuzzyDescriptorRobustness(unittest.TestCase):
    def test_first_pixel_redraw_does_not_renumber_entire_geometry(self):
        original = drawing()
        changed = redraw(at=(0, 0))
        self.assertNotEqual(fingerprint(original)["topology"],
                            fingerprint(changed)["topology"])
        result = similarity(describe(original), describe(changed))
        self.assertGreaterEqual(result["score"], .94)
        self.assertGreater(result["boundary_similarity"], .95)

    def test_palette_permutation_and_redraw_can_retain_local_geometry(self):
        result = similarity(describe(drawing()),
                            describe(redraw(recolour(drawing()))))
        self.assertGreaterEqual(result["score"], .94)
        self.assertEqual(result["alpha_similarity"], 1)

    def test_opaque_alpha_equality_does_not_make_different_drawings_match(self):
        other = Image.new("RGBA", (16, 16), (250, 250, 250, 255))
        for y in range(16):
            for x in range(16):
                if x % 2 == 0:
                    other.putpixel((x, y), (0, 0, 0, 255))
        result = similarity(describe(drawing()), describe(other))
        self.assertEqual(result["alpha_similarity"], 1)
        self.assertLess(result["score"], .94)

    def test_unique_colour_gradients_do_not_match_from_equality_edges(self):
        ascending = Image.new("RGBA", (16, 16))
        ascending.putdata([(x*16, y*16, (x+y)*8, 255)
                           for y in range(16) for x in range(16)])
        descending = recolour(ascending)
        result = similarity(describe(ascending), describe(descending))
        self.assertLess(result["score"], .94)

    def test_hidden_transparent_rgb_has_no_descriptor_effect(self):
        first, second = drawing(), drawing()
        first.putpixel((0, 0), (1, 2, 3, 0))
        second.putpixel((0, 0), (230, 50, 180, 0))
        self.assertEqual(similarity(describe(first), describe(second))["score"], 1)

    def test_partial_alpha_is_preserved_in_similarity(self):
        changed = drawing()
        changed.putpixel((1, 1), (*changed.getpixel((1, 1))[:3], 127))
        self.assertLess(similarity(describe(drawing()), describe(changed))[
            "alpha_similarity"], 1)

    def test_broad_index_buckets_are_reported_and_not_arbitrarily_truncated(self):
        descriptor = describe(drawing())
        descriptors = {f"tile/{i:03d}": descriptor for i in range(20)}
        keys, diagnostics = CandidateIndex(descriptors).query(descriptor, max_bucket=4)
        self.assertFalse(keys)
        self.assertTrue(diagnostics["overflow_buckets"])

    def test_index_results_do_not_depend_on_dictionary_order(self):
        descriptors = {"z": describe(redraw()), "a": describe(drawing())}
        first = CandidateIndex(descriptors).query(describe(drawing()))
        second = CandidateIndex(dict(reversed(list(descriptors.items())))).query(
            describe(drawing()))
        self.assertEqual(first, second)
        self.assertEqual(first[0], sorted(first[0]))


class TestFuzzyEvidenceRobustness(unittest.TestCase):
    def test_duplicate_grass_occurrences_remain_alternatives(self):
        report = build_fuzzy_report(corpus_pair(duplicates=50))
        source = query_for(report, "A")
        self.assertEqual(len(source["source_occurrences"]), 50)
        candidates = candidates_for(report, source)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(len(candidate["destination_occurrences"]), 50)
        self.assertEqual(candidate["occurrence_identity"], "AMBIGUOUS")
        self.assertTrue(candidate["requires_review"])
        self.assertFalse(candidate["used_for_family_grouping"])
        self.assertFalse(candidate["historical_identity_established"])

    def test_equal_scoring_redraws_remain_ambiguous(self):
        corpus = Corpus()
        sheet(corpus, "A", [drawing()])
        # Different RGB colours with the same integer weighted luminance:
        # 77*(+1) + 150*(+2) + 29*(-13) == 0. Both routes tie exactly.
        sheet(corpus, "B", [redraw(colour=(100, 130, 170, 255)),
                            redraw(colour=(101, 132, 157, 255))])
        report = build_fuzzy_report(corpus)
        candidates = candidates_for(report, query_for(report, "A"))
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["score"], candidates[1]["score"])
        self.assertTrue(all(candidate["ambiguous_rank"] for candidate in candidates))
        self.assertTrue(all(candidate["requires_review"] for candidate in candidates))

    def test_better_candidate_is_not_required_at_same_cell(self):
        corpus = Corpus()
        source = sheet(corpus, "A", [drawing()])
        destination = sheet(corpus, "B", [Image.new("RGBA", (16, 16)), redraw()])
        report = build_fuzzy_report(corpus)
        candidates = candidates_for(report, query_for(report, "A"))
        self.assertTrue(candidates)
        self.assertIn(destination.id + "/cell/1", candidates[0]["destination_occurrences"])
        self.assertIn(source.id + "/cell/0", query_for(report, "A")["source_occurrences"])

    def test_same_chapter_occurrences_never_become_cross_chapter_donors(self):
        corpus = Corpus()
        sheet(corpus, "A", [drawing(), redraw()])
        report = build_fuzzy_report(corpus)
        self.assertFalse(report["fuzzy_candidates"])

    def test_shared_art_uses_an_available_image_without_losing_source_occurrences(self):
        corpus = Corpus()
        missing_image = sheet(corpus, "A", [drawing()])
        available_image = sheet(corpus, "A", [drawing()], entry=1)
        sheet(corpus, "B", [redraw()])
        del corpus.images[missing_image.id]
        report = build_fuzzy_report(corpus)
        query = query_for(report, "A")
        self.assertEqual(set(query["source_occurrences"]),
                         {missing_image.id + "/cell/0", available_image.id + "/cell/0"})
        self.assertTrue(candidates_for(report, query))

    def test_strong_exact_or_topology_cross_chapter_matches_skip_fuzzy_queries(self):
        for other in (drawing(), recolour(drawing())):
            with self.subTest(exact=fingerprint(other)["exact"] == fingerprint(drawing())["exact"]):
                report = build_fuzzy_report(corpus_pair(right=other))
                self.assertFalse(report["unresolved_queries"])
                self.assertFalse(report["fuzzy_candidates"])

    def test_alpha_disagreement_cannot_be_rescued_by_opaque_structure(self):
        changed = redraw()
        for x in range(16):
            changed.putpixel((x, 0), (0, 0, 0, 0))
        report = build_fuzzy_report(corpus_pair(right=changed))
        self.assertFalse(report["fuzzy_candidates"])

    def test_mobile_revision_does_not_acquire_genuine_recovery_provenance(self):
        report = build_fuzzy_report(corpus_pair())
        candidates = candidates_for(report, query_for(report, "A"))
        self.assertTrue(candidates)
        self.assertTrue(all(candidate["method"] == "FUZZY_MOBILE" for candidate in candidates))
        self.assertTrue(all(candidate["provenance_if_used"] == "UNKNOWN" for candidate in candidates))

    def test_android_projection_remains_android_derived(self):
        corpus = Corpus()
        sheet(corpus, "A", [drawing()])
        android_sheet(corpus, drawing())
        report = build_fuzzy_report(corpus)
        query = query_for(report, "A")
        candidates = candidates_for(report, query, "android")
        self.assertTrue(candidates)
        self.assertFalse(query["mobile_candidates"])
        self.assertTrue(all(candidate["method"].startswith("ANDROID_") for candidate in candidates))
        self.assertTrue(all(candidate["provenance_if_used"] == "ANDROID_DERIVED" for candidate in candidates))
        self.assertTrue(all(candidate["requires_review"] for candidate in candidates))

    def test_manual_family_disagreement_does_not_overwrite_seed(self):
        corpus = Corpus()
        left = sheet(corpus, "A", [drawing()], mapping={"manual_confirmed": True, "mc_id": 17})
        right = sheet(corpus, "B", [redraw()], mapping={"manual_confirmed": True, "mc_id": 18})
        before = copy.deepcopy([left.metadata, right.metadata])
        report = build_fuzzy_report(corpus)
        candidates = candidates_for(report, query_for(report, "A"))
        self.assertTrue(candidates)
        self.assertTrue(all(candidate["manual_assessment"]["manual_conflict"]
                            for candidate in candidates))
        self.assertTrue(all(candidate["action"] == "retained_manual_answer_review_required"
                            for candidate in candidates))
        self.assertTrue(all(not candidate["used_for_family_grouping"] for candidate in candidates))
        self.assertEqual([left.metadata, right.metadata], before)

    def test_source_order_and_cache_do_not_change_report(self):
        corpus = corpus_pair()
        baseline = json_text(build_fuzzy_report(corpus))
        corpus.sheets.reverse()
        corpus.tiles.reverse()
        corpus.images = dict(reversed(list(corpus.images.items())))
        self.assertEqual(json_text(build_fuzzy_report(corpus)), baseline)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first = json_text(build_fuzzy_report(corpus, cache_dir=directory))
            second = json_text(build_fuzzy_report(corpus, cache_dir=directory))
            self.assertEqual(first, baseline)
            self.assertEqual(second, baseline)

    def test_fuzzy_does_not_change_existing_graph_or_held_out_counts(self):
        corpus = corpus_pair()
        exact_before = json_text(build_report(corpus))
        held_out_before = json_text(build_leave_one_out_report(corpus, include_android=False))
        image_bytes = {key: value.tobytes() for key, value in corpus.images.items()}
        sheet_metadata = copy.deepcopy([value.metadata for value in corpus.sheets])
        report = build_fuzzy_report(corpus)
        self.assertTrue(report["fuzzy_candidates"])
        self.assertEqual(json_text(build_report(corpus)), exact_before)
        self.assertEqual(json_text(build_leave_one_out_report(corpus, include_android=False)), held_out_before)
        self.assertEqual({key: value.tobytes() for key, value in corpus.images.items()}, image_bytes)
        self.assertEqual([value.metadata for value in corpus.sheets], sheet_metadata)


if __name__ == "__main__":
    unittest.main()
