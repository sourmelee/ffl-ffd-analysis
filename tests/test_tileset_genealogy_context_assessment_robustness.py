"""Adversarial map-context assessment checks using retail-free native artwork.

Independent map identity can add occurrence-level review evidence. It cannot
turn a fuzzy artwork group into a historical identification or a donor plan.
"""
from __future__ import annotations

import copy
import hashlib
import unittest

from PIL import Image

from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.context_assessment import build_context_assessment
from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.leave_one_out import build_leave_one_out_report
from ffd.tileset_genealogy.map_context import build_map_context_report
from ffd.tileset_genealogy.map_context_sources import ContextMap
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import json_text
from tests.test_tileset_genealogy import sheet
from tests.test_tileset_genealogy_fuzzy_robustness import drawing, redraw


def _hash(label):
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _android_sheet(corpus, cells, *, mc=17, variant=0):
    image = Image.new("RGBA", (32 * len(cells), 32))
    for cell, art in enumerate(cells):
        image.paste(art.resize((32, 32), Image.Resampling.NEAREST), (cell * 32, 0))
    occurrence = Sheet(f"android/mc/{mc}/variant/{variant}", "android", "synthetic",
                       image.width, image.height, 32, 32, mc_id=mc, variant=variant)
    add_sheet(corpus, occurrence, image, keep_image=True)
    return occurrence


def _fixture(*, source_cells=None, destination_cells=None, mapping=None):
    corpus = Corpus()
    source = sheet(corpus, "A", source_cells or [drawing()], mapping=mapping)
    destination = _android_sheet(corpus, destination_cells or [redraw()])
    mobile = ContextMap("mobile/A/mpk/0/map/7", "mobile", 4, 4, [[0] * 16],
        {0: {"entry": 0, "palette": 0, "attribute_cell_count": len(source_cells or [0])}},
        chapter="A", map_id=7, raw_sha256=_hash("mobile-map-A"),
        animation_known_slots={0})
    android = ContextMap("android/mpkh/2/pack/0/map/99", "android", 4, 4, [[0] * 16],
        {0: {"mc_id": 17, "variant": 0,
             "attribute_cell_count": len(destination_cells or [0])}},
        group=2, map_id=99, raw_sha256=_hash("android-map-A"),
        animation_known_slots={0})
    corpus.map_data = {mobile.id: mobile, android.id: android}
    return corpus, mobile, android, source, destination


def _confirmed(mobile, android, **changes):
    pair = {"mobile": mobile.id, "android": android.id, "confirmed": True,
        "mobile_sha256": mobile.raw_sha256, "android_sha256": android.raw_sha256,
        "evidence": "Independent event and entrance review",
        "independent_of_tile_matching": True, "identity_basis": "manual_map_review",
        "review_reference": "Synthetic entrance/event reference", "layers": [[0, 0]]}
    pair.update(changes)
    return {"pairs": [pair]}


def _candidate(fuzzy, source, destination):
    source_id, destination_id = source.id + "/cell/0", destination.id + "/cell/0"
    queries = {query["id"]: query for query in fuzzy["unresolved_queries"]}
    return next(candidate for candidate in fuzzy["fuzzy_candidates"]
                if source_id in queries[candidate["source_query"]]["source_occurrences"]
                and destination_id in candidate["destination_occurrences"])


def _assessment(report, candidate):
    return next(row for row in report["candidate_assessments"]
                if row["source_candidate"] == candidate["id"])


def _observations(report, ids):
    by_id = {row["id"]: row for row in report["occurrence_observations"]}
    return [by_id[key] for key in ids]


class TestIndependentMapIdentity(unittest.TestCase):
    def test_confirmed_coordinates_add_review_evidence_without_historical_identity(self):
        corpus, mobile, android, source, destination = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        candidate = _candidate(fuzzy, source, destination)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, candidate)
        self.assertEqual(assessed["status"], "COORDINATE_SUPPORTED_MEMBER_PAIRS")
        self.assertEqual(len(assessed["confirmed_support"]), 1)
        observation, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observation["source"], source.id + "/cell/0")
        self.assertEqual(observation["destination"], destination.id + "/cell/0")
        self.assertEqual(observation["basis"], "INDEPENDENT_CONFIRMED")
        self.assertTrue(observation["static"])
        self.assertEqual(observation["unique_coordinate_count"], 16)
        self.assertEqual(observation["raw_coordinate_count"], 16)
        self.assertEqual(len(observation["samples"]), 8)
        self.assertEqual(len(observation["coordinate_sha256"]), 64)
        self.assertEqual(len(report["confirmed_map_pairs"]), 1)
        self.assertTrue(assessed["requires_review"])
        for key in ("historical_identity_established", "used_for_family_grouping",
                    "used_for_map_pairing", "used_for_leave_one_out"):
            self.assertIs(assessed[key], False)

    def test_missing_independence_attestation_is_rejected(self):
        corpus, mobile, android, _, _ = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        for key in ("independent_of_tile_matching", "identity_basis", "review_reference"):
            manifest = _confirmed(mobile, android)
            del manifest["pairs"][0][key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                build_context_assessment(corpus, fuzzy, manifest)
        for changes in ({"independent_of_tile_matching": False},
                        {"review_reference": ""}, {"evidence": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build_context_assessment(corpus, fuzzy, _confirmed(mobile, android, **changes))

    def test_confirmed_pair_requires_both_current_map_hashes(self):
        corpus, mobile, android, _, _ = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        for key in ("mobile_sha256", "android_sha256"):
            missing = _confirmed(mobile, android)
            del missing["pairs"][0][key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                build_context_assessment(corpus, fuzzy, missing)
            with self.subTest(stale=key), self.assertRaises(ValueError):
                build_context_assessment(corpus, fuzzy,
                    _confirmed(mobile, android, **{key: _hash("stale source")}))

    def test_an_unconfirmed_manifest_record_is_never_independent_confirmation(self):
        corpus, mobile, android, source, destination = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        manifest = {"pairs": [{"mobile": mobile.id, "android": android.id,
                                "confirmed": False}]}
        report = build_context_assessment(corpus, fuzzy, manifest)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertFalse(report["confirmed_map_pairs"])
        self.assertFalse(assessed["confirmed_support"])
        self.assertFalse(assessed["confirmed_alternatives"])
        self.assertTrue(all(row["basis"] != "INDEPENDENT_CONFIRMED"
                            for row in report["occurrence_observations"]))

    def test_no_manifest_means_no_independent_evidence(self):
        corpus, _, _, source, destination = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertEqual(assessed["status"], "NO_INDEPENDENT_MAP_EVIDENCE")
        self.assertFalse(report["confirmed_map_pairs"])
        self.assertFalse(assessed["confirmed_support"])

    def test_excluding_unconfirmed_review_does_not_create_confirmation(self):
        corpus, _, _, source, destination = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, include_unconfirmed=False)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertFalse(assessed["unconfirmed_matches"])
        self.assertFalse(assessed["confirmed_support"])
        self.assertFalse(report["confirmed_map_pairs"])

    def test_a_strong_automatic_layout_is_still_unconfirmed_review(self):
        from tests.test_tileset_genealogy_map_context import fixture
        corpus, mobile, android, source = fixture()
        mobile.raw_sha256, android.raw_sha256 = _hash("mobile strong layout"), _hash("android strong layout")
        fuzzy = build_fuzzy_report(corpus)
        original_maps = build_map_context_report(corpus)
        self.assertEqual(original_maps["summary"]["unique_strong_content_pairs"], 1)
        report = build_context_assessment(corpus, fuzzy)
        self.assertFalse(report["confirmed_map_pairs"])
        self.assertTrue(report["map_review_proposals"])
        observed = [row for row in report["occurrence_observations"]
                    if row["source"] == source.id + "/cell/0"]
        self.assertTrue(observed)
        self.assertTrue(all(row["basis"] == "UNCONFIRMED_REVIEW" for row in observed))
        self.assertTrue(all(not row["confirmed_support"] for row in report["candidate_assessments"]))

    def test_absent_layers_require_explicit_alignment(self):
        corpus, mobile, android, source, destination = _fixture()
        android.layers = [None, android.layers[0]]
        fuzzy = build_fuzzy_report(corpus)
        with self.assertRaises(ValueError):
            build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        manifest = _confirmed(mobile, android, layers=[[0, 1]])
        report = build_context_assessment(corpus, fuzzy, manifest)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertTrue(assessed["confirmed_support"])

    def test_invalid_layer_alignment_and_dimensions_are_rejected(self):
        corpus, mobile, android, _, _ = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        for layers in ([[0, 0], [0, 0]], [[-1, 0]], [[0, 8]], [["0", 0]], []):
            with self.subTest(layers=layers), self.assertRaises(ValueError):
                build_context_assessment(corpus, fuzzy,
                    _confirmed(mobile, android, layers=layers))
        android.width = 8
        with self.assertRaises(ValueError):
            build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))


class TestOccurrenceScopeAndProvenance(unittest.TestCase):
    def test_grouped_duplicate_candidates_retain_unobserved_occurrence_ambiguity(self):
        corpus, mobile, android, source, destination = _fixture(
            source_cells=[drawing(), drawing()], destination_cells=[redraw(), redraw()])
        fuzzy = build_fuzzy_report(corpus)
        candidate = _candidate(fuzzy, source, destination)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, candidate)
        observed, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observed["source"], source.id + "/cell/0")
        self.assertEqual(observed["destination"], destination.id + "/cell/0")
        self.assertEqual(len(assessed["source_occurrences"]), 2)
        self.assertEqual(len(assessed["destination_occurrences"]), 2)
        self.assertEqual(assessed["occurrence_identity"], "AMBIGUOUS")
        self.assertTrue(assessed["requires_review"])
        self.assertFalse(assessed["historical_identity_established"])

    def test_variant_zero_fallback_records_native_destination_occurrence(self):
        corpus, mobile, android, source, destination = _fixture()
        android.slots[0]["variant"] = 9
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        observation, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observation["destination"], destination.id + "/cell/0")
        self.assertIn("/variant/0/", observation["destination"])
        self.assertNotIn("/variant/9/", observation["destination"])

    def test_animated_or_unknown_attribute_cells_are_unverified_not_static_support(self):
        for mode in ("mobile_animated", "android_animated", "unknown", "outside_attributes"):
            corpus, mobile, android, source, destination = _fixture()
            if mode == "mobile_animated": mobile.animated.add((0, 0))
            elif mode == "android_animated": android.animated.add((0, 0))
            elif mode == "unknown": mobile.animation_known_slots.clear()
            else: android.slots[0]["attribute_cell_count"] = 0
            fuzzy = build_fuzzy_report(corpus)
            report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
            assessed = _assessment(report, _candidate(fuzzy, source, destination))
            with self.subTest(mode=mode):
                self.assertEqual(assessed["status"], "UNVERIFIED_BASE_CELL_OBSERVATIONS_ONLY")
                self.assertFalse(assessed["confirmed_support"])
                self.assertTrue(assessed["confirmed_unverified"])
                self.assertTrue(all(not row["static"] for row in
                    _observations(report, assessed["confirmed_unverified"])))

    def test_alternative_at_one_coordinate_does_not_globally_reject_shared_artwork(self):
        unrelated = Image.new("RGBA", (16, 16), (200, 30, 60, 255))
        corpus, mobile, android, source, destination = _fixture(
            source_cells=[drawing(), drawing()], destination_cells=[redraw(), unrelated])
        mobile.layers = [[0] * 8 + [1] * 8]
        android.layers = [[1] * 8 + [0] * 8]
        fuzzy = build_fuzzy_report(corpus)
        candidate = _candidate(fuzzy, source, destination)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, candidate)
        self.assertEqual(assessed["status"], "MIXED_COORDINATE_OBSERVATIONS")
        support, = _observations(report, assessed["confirmed_support"])
        alternative, = _observations(report, assessed["confirmed_alternatives"])
        self.assertEqual(support["source"], source.id + "/cell/1")
        self.assertEqual(alternative["source"], source.id + "/cell/0")
        self.assertEqual(support["destination"], destination.id + "/cell/0")
        self.assertEqual(alternative["destination"], destination.id + "/cell/1")
        self.assertEqual(assessed["occurrence_identity"], "AMBIGUOUS")
        self.assertTrue(assessed["requires_review"])

    def test_only_an_observed_alternative_stays_local_review_evidence(self):
        unrelated = Image.new("RGBA", (16, 16), (200, 30, 60, 255))
        corpus, mobile, android, source, destination = _fixture(
            destination_cells=[redraw(), unrelated])
        android.layers = [[1] * 16]
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertEqual(assessed["status"], "OBSERVED_ALTERNATIVE_AT_COORDINATES")
        self.assertFalse(assessed["confirmed_support"])
        self.assertTrue(assessed["confirmed_alternatives"])
        self.assertTrue(assessed["requires_review"])
        self.assertFalse(assessed["historical_identity_established"])

    def test_unobserved_source_is_distinguished_from_an_observed_alternative(self):
        unrelated = Image.new("RGBA", (16, 16), (200, 30, 60, 255))
        corpus, mobile, android, source, destination = _fixture(
            source_cells=[drawing(), unrelated], destination_cells=[redraw(), unrelated])
        mobile.layers = [[1] * 16]
        android.layers = [[1] * 16]
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertEqual(assessed["status"], "UNOBSERVED_IN_CONFIRMED_MAPS")
        self.assertFalse(assessed["confirmed_support"])
        self.assertFalse(assessed["confirmed_alternatives"])

    def test_mobile_to_mobile_fuzzy_candidates_get_no_transitive_map_support(self):
        corpus, mobile, android, source, destination = _fixture()
        sheet(corpus, "B", [redraw()])
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        mobile_rows = [row for row in report["candidate_assessments"]
                       if row["method"] == "FUZZY_MOBILE"]
        self.assertTrue(mobile_rows)
        for row in mobile_rows:
            self.assertEqual(row["status"], "NOT_ASSESSED_MOBILE_TO_MOBILE")
            self.assertFalse(row["confirmed_support"])
            self.assertEqual(row["provenance_if_used"], "UNKNOWN")
        android_row = _assessment(report, _candidate(fuzzy, source, destination))
        self.assertEqual(android_row["provenance_if_used"], "ANDROID_DERIVED")

    def test_manual_disagreement_and_saved_flags_are_preserved(self):
        corpus, mobile, android, source, destination = _fixture(
            mapping={"manual_confirmed": True, "mc_id": 99, "variant": 0})
        before = copy.deepcopy(source.metadata)
        fuzzy = build_fuzzy_report(corpus)
        candidate = _candidate(fuzzy, source, destination)
        self.assertTrue(candidate["manual_assessment"]["manual_conflict"])
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, candidate)
        self.assertEqual(assessed["manual_assessment"], candidate["manual_assessment"])
        self.assertEqual(assessed["candidate_confidence"], candidate["confidence"])
        self.assertEqual(source.metadata, before)
        self.assertFalse(assessed["historical_identity_established"])

    def test_ties_and_incomplete_search_are_not_resolved_by_one_observed_member(self):
        corpus, mobile, android, source, destination = _fixture(destination_cells=[
            redraw(colour=(100, 130, 170, 255)), redraw(colour=(101, 132, 157, 255))])
        fuzzy = build_fuzzy_report(corpus, max_candidates=1)
        self.assertTrue(fuzzy["fuzzy_candidates"])
        candidate = fuzzy["fuzzy_candidates"][0]
        self.assertTrue(candidate["ambiguous_rank"])
        self.assertTrue(candidate["search_incomplete"])
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, candidate)
        self.assertEqual(assessed["ambiguous_rank"], candidate["ambiguous_rank"])
        self.assertEqual(assessed["search_incomplete"], candidate["search_incomplete"])
        self.assertEqual(assessed["candidate_confidence"], candidate["confidence"])
        self.assertTrue(assessed["requires_review"])


class TestDeterminismAndEvidenceIsolation(unittest.TestCase):
    def test_repeated_own_drawing_does_not_count_as_independent_neighbour_evidence(self):
        corpus, mobile, android, source, destination = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, _confirmed(mobile, android))
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        observation, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observation["maximum_independent_neighbour_drawings"], 0)
        self.assertEqual(observation["positions_with_two_independent_neighbour_drawings"], 0)

    def test_aliased_identical_map_bytes_do_not_double_independent_coordinates(self):
        corpus, mobile, android, source, destination = _fixture()
        duplicate_mobile, duplicate_android = copy.deepcopy(mobile), copy.deepcopy(android)
        duplicate_mobile.id = "mobile/A/mpk/0/map/8"
        duplicate_mobile.map_id = 8
        duplicate_android.id = "android/mpkh/9/pack/0/map/100"
        duplicate_android.map_id = 100
        duplicate_android.group = 9
        corpus.map_data.update({duplicate_mobile.id: duplicate_mobile,
                               duplicate_android.id: duplicate_android})
        manifest = _confirmed(mobile, android)
        manifest["pairs"].extend(_confirmed(duplicate_mobile, duplicate_android)["pairs"])
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, manifest)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        observation, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observation["raw_coordinate_count"], 32)
        self.assertEqual(observation["unique_coordinate_count"], 16)
        self.assertEqual(observation["distinct_hashed_map_pairs"], 1)
        self.assertEqual(len(observation["map_pairs"]), 2)

    def test_distinct_map_content_hashes_keep_separate_coordinate_evidence(self):
        corpus, mobile, android, source, destination = _fixture()
        other_mobile, other_android = copy.deepcopy(mobile), copy.deepcopy(android)
        other_mobile.id = "mobile/A/mpk/0/map/8"
        other_android.id = "android/mpkh/9/pack/0/map/100"
        other_mobile.raw_sha256 = _hash("different mobile events")
        other_android.raw_sha256 = _hash("different android events")
        corpus.map_data.update({other_mobile.id: other_mobile, other_android.id: other_android})
        manifest = _confirmed(mobile, android)
        manifest["pairs"].extend(_confirmed(other_mobile, other_android)["pairs"])
        fuzzy = build_fuzzy_report(corpus)
        report = build_context_assessment(corpus, fuzzy, manifest)
        assessed = _assessment(report, _candidate(fuzzy, source, destination))
        observation, = _observations(report, assessed["confirmed_support"])
        self.assertEqual(observation["raw_coordinate_count"], 32)
        self.assertEqual(observation["unique_coordinate_count"], 32)
        self.assertEqual(observation["distinct_hashed_map_pairs"], 2)

    def test_fuzzy_assessment_does_not_feed_back_into_map_pairing_or_recovery(self):
        corpus, mobile, android, _, _ = _fixture()
        fuzzy = build_fuzzy_report(corpus)
        before_fuzzy = json_text(fuzzy)
        before_maps = json_text(build_map_context_report(corpus))
        before_exact = json_text(build_report(corpus))
        before_donors = json_text(build_leave_one_out_report(corpus))
        first = json_text(build_context_assessment(corpus, fuzzy, _confirmed(mobile, android)))
        second = json_text(build_context_assessment(corpus, fuzzy, _confirmed(mobile, android)))
        self.assertEqual(first, second)
        self.assertEqual(json_text(fuzzy), before_fuzzy)
        self.assertEqual(json_text(build_map_context_report(corpus)), before_maps)
        self.assertEqual(json_text(build_report(corpus)), before_exact)
        self.assertEqual(json_text(build_leave_one_out_report(corpus)), before_donors)

    def test_input_order_and_runtime_images_are_not_mutated(self):
        corpus, mobile, android, _, _ = _fixture(source_cells=[drawing(), drawing()],
                                               destination_cells=[redraw(), redraw()])
        fuzzy = build_fuzzy_report(corpus)
        manifest = _confirmed(mobile, android)
        before = copy.deepcopy((manifest, fuzzy, mobile, android, corpus.manual_evidence))
        image_bytes = {key: value.tobytes() for key, value in corpus.images.items()}
        expected = json_text(build_context_assessment(corpus, fuzzy, manifest))
        corpus.map_data = dict(reversed(list(corpus.map_data.items())))
        corpus.sheets.reverse()
        corpus.tiles.reverse()
        corpus.images = dict(reversed(list(corpus.images.items())))
        self.assertEqual(json_text(build_context_assessment(corpus, fuzzy, manifest)), expected)
        self.assertEqual((manifest, fuzzy, mobile, android, corpus.manual_evidence), before)
        self.assertEqual({key: value.tobytes() for key, value in corpus.images.items()}, image_bytes)


if __name__ == "__main__":
    unittest.main()
