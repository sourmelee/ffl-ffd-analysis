"""Saved fuzzy graphs bind to current native evidence before map assessment."""
import copy
import json
import unittest

from ffd.tileset_genealogy.context_binding import validate_fuzzy_report
from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.inventory import mapping_evidence
from ffd.tileset_genealogy.model import Sheet, record
from tests.test_tileset_genealogy_fuzzy_robustness import (
    android_sheet, corpus_pair, drawing, query_for,
)


def fixture(*, android=True, real_sources=False, duplicates=1):
    corpus = corpus_pair(duplicates=duplicates)
    if android:
        android_sheet(corpus, drawing())
    if real_sources:
        for sheet in corpus.sheets:
            path = "/retail/" + (sheet.chapter + ".sp" if sheet.platform == "mobile" else "decoded")
            sheet.source = path
            source = {"path": path, "role": sheet.platform,
                      "kind": "file" if sheet.platform == "mobile" else "directory",
                      "sha256": "a"*64 if sheet.platform == "mobile" else None}
            if sheet.platform == "mobile":
                source["chapter"] = sheet.chapter
                sheet.metadata["chunk_sha256"] = "b"*64
            else:
                sheet.metadata["source_sha256"] = "c"*64
            corpus.sources.append(source)
        corpus.sources.append({"path": "/repo/data/custom_palettes.json", "role": "existing_evidence",
                               "kind": "file", "sha256": "d"*64})
    return corpus, copy.deepcopy(build_fuzzy_report(corpus))


class TestContextBinding(unittest.TestCase):
    def test_synthetic_report_binds_without_retail_artifacts(self):
        corpus, report = fixture()
        bound = validate_fuzzy_report(corpus, report)
        self.assertEqual(bound, {"bound_sources": 0, "bound_sheets": 3,
            "bound_tiles": len(report["tile_occurrences"]),
            "bound_candidates": len(report["fuzzy_candidates"]),
            "source_binding": "synthetic_native_occurrences_only"})

    def test_native_sources_and_consumed_blobs_are_bound(self):
        corpus, report = fixture(real_sources=True)
        result = validate_fuzzy_report(corpus, report)
        self.assertEqual(result["bound_sources"], 4)
        self.assertEqual(result["source_binding"], "artifact_and_native_occurrences")

    def test_schema_5_saved_report_survives_schema_6_reader(self):
        corpus, report = fixture()
        for version in (5, 6):
            report["schema_version"] = version
            validate_fuzzy_report(corpus, report)

    def test_serialized_tuples_and_ordering_are_normalized_without_mutation(self):
        corpus, _ = fixture()
        corpus.sheets[0].metadata["tuple"] = ((1, 2), (3, 4))
        report = json.loads(json.dumps(build_fuzzy_report(corpus)))
        before = copy.deepcopy(report), [record(s) for s in corpus.sheets]
        corpus.sheets.reverse(); corpus.tiles.reverse()
        report["tileset_occurrences"].reverse(); report["tile_occurrences"].reverse()
        validate_fuzzy_report(corpus, report)
        self.assertEqual(sorted(before[1], key=lambda s:s["id"]),
                         sorted([record(s) for s in corpus.sheets], key=lambda s:s["id"]))
        self.assertEqual(before[0]["fuzzy_candidates"], report["fuzzy_candidates"])

    def test_extra_current_assessment_source_roles_are_ignored(self):
        corpus, report = fixture(real_sources=True)
        corpus.sources.append({"role": "fuzzy_review_input", "path": "/saved/report.json"})
        self.assertEqual(validate_fuzzy_report(corpus, report)["bound_sources"], 4)

    def test_artifact_hash_change_and_stale_evidence_fail(self):
        for role in ("mobile", "android", "existing_evidence"):
            corpus, report = fixture(real_sources=True)
            next(s for s in corpus.sources if s["role"] == role)["sha256"] = "e"*64
            with self.subTest(role=role), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_source_records_cannot_be_removed_from_a_real_report(self):
        corpus, report = fixture(real_sources=True)
        report["sources"] = []
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_source_identity_without_hash_cannot_establish_real_binding(self):
        corpus, report = fixture(real_sources=True)
        corpus.sources[0]["sha256"] = None
        report["sources"] = copy.deepcopy(corpus.sources)
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_sheet_requires_a_matching_source_and_consumed_blob_hash(self):
        for change in ("source", "blob"):
            corpus, _ = fixture(real_sources=True)
            if change == "source": corpus.sheets[0].source = "/unknown.sp"
            else: del corpus.sheets[0].metadata["chunk_sha256"]
            report = build_fuzzy_report(corpus)
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_duplicate_source_records_are_not_independent_evidence(self):
        corpus, _ = fixture(real_sources=True)
        corpus.sources.append(copy.deepcopy(corpus.sources[0]))
        report = build_fuzzy_report(corpus)
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_sheet_changes_under_same_identity_are_rejected(self):
        for field, value in (("palette", 99), ("source", "changed"), ("width", 160)):
            corpus, report = fixture()
            setattr(corpus.sheets[0], field, value)
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_changed_manual_metadata_is_stale_even_when_pixels_survive(self):
        corpus, report = fixture()
        corpus.sheets[0].metadata["android_mapping"] = {"manual_confirmed": True, "mc_id": 99}
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_native_tile_change_under_same_id_is_rejected(self):
        for field, value in (("exact", "e"*64), ("topology", "e"*64), ("column", 99)):
            corpus, report = fixture()
            setattr(corpus.tiles[0], field, value)
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_report_cannot_add_an_unknown_native_tile(self):
        corpus, report = fixture()
        report["tile_occurrences"][0]["id"] = "unknown/cell/0"
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_duplicate_graph_ids_are_rejected(self):
        for field in ("tileset_occurrences", "tile_occurrences", "artwork_classes",
                      "unresolved_queries", "fuzzy_candidates"):
            corpus, report = fixture()
            report[field].append(copy.deepcopy(report[field][0]))
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_missing_graph_references_raise_value_error(self):
        for field, subfield in (("artwork_classes", "occurrences"),
            ("unresolved_queries", "source_occurrences"), ("fuzzy_candidates", "destination_occurrences")):
            corpus, report = fixture()
            report[field][0][subfield] = ["unknown"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_unhashable_graph_references_raise_value_error(self):
        for field, subfield in (("unresolved_queries", "source_art"),
            ("fuzzy_candidates", "source_query"), ("fuzzy_candidates", "destination_art")):
            corpus, report = fixture()
            report[field][0][subfield] = []
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_query_identity_and_chapter_are_bound_to_native_source_class(self):
        for change in ("id", "chapter", "source_art"):
            corpus, report = fixture()
            query = query_for(report, "A")
            query[change] = "wrong"
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_grouped_native_alternatives_cannot_be_silently_dropped(self):
        for field in ("art", "query", "candidate"):
            corpus, report = fixture(duplicates=2)
            if field == "art":
                art = next(a for a in report["artwork_classes"] if a["platform"] == "mobile")
                art["occurrences"].pop()
            elif field == "query": report["unresolved_queries"][0]["source_occurrences"].pop()
            else:
                candidate = next(c for c in report["fuzzy_candidates"] if c["method"] == "FUZZY_MOBILE")
                candidate["destination_occurrences"].pop()
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_candidate_id_is_content_and_query_bound(self):
        corpus, report = fixture()
        candidate = report["fuzzy_candidates"][0]
        old = candidate["id"]; candidate["id"] = "fuzzy_candidate/" + "e"*64
        for query in report["unresolved_queries"]:
            for platform in ("mobile", "android"):
                query[platform+"_candidates"] = [candidate["id"] if key == old else key
                                                 for key in query[platform+"_candidates"]]
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_candidate_cannot_be_linked_to_wrong_platform_tier_or_query(self):
        corpus, report = fixture()
        query = query_for(report, "A")
        query["android_candidates"].append(query["mobile_candidates"].pop())
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_unlinked_candidate_is_not_a_closed_graph(self):
        corpus, report = fixture()
        query_for(report, "A")["mobile_candidates"] = []
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_review_only_flags_are_literal_false_and_required(self):
        for field in ("used_for_family_grouping", "used_for_map_pairing", "used_for_leave_one_out",
                      "historical_identity_established", "exact_target_pixels_recovered"):
            for value in (True, 0, None):
                corpus, report = fixture()
                report["fuzzy_candidates"][0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    validate_fuzzy_report(corpus, report)

    def test_review_requirement_cannot_be_disabled(self):
        corpus, report = fixture()
        report["fuzzy_candidates"][0]["requires_review"] = False
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_native_and_android_provenance_cannot_be_regraded(self):
        for method in ("FUZZY_MOBILE", "ANDROID_PROJECTED_EXACT"):
            corpus, report = fixture()
            candidate = next(c for c in report["fuzzy_candidates"] if c["method"] == method)
            candidate["provenance_if_used"] = "GENUINE_OTHER_MOBILE"
            with self.subTest(method=method), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_android_projection_is_checked_against_native_runtime_images(self):
        corpus, report = fixture()
        android = next(s for s in corpus.sheets if s.platform == "android")
        corpus.images[android.id].putpixel((0,0), (255,0,0,255))
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_android_runtime_images_are_required_only_for_referenced_classes(self):
        corpus, report = fixture()
        corpus.images.clear()
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)
        corpus, report = fixture(android=False)
        corpus.images.clear()
        validate_fuzzy_report(corpus, report)

    def test_android_analysis_fingerprint_cannot_be_substituted(self):
        corpus, report = fixture()
        art = next(a for a in report["artwork_classes"] if a["platform"] == "android")
        art["analysis_topology"] = "e"*64
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_projected_equal_native_variant_cannot_be_removed_from_every_saved_group(self):
        corpus, _ = fixture()
        original = next(sheet for sheet in corpus.sheets if sheet.platform == "android")
        changed = corpus.images[original.id].copy()
        # Pillow's fixed nearest projection samples odd coordinates. This native
        # change survives at 32px while both drawings still project identically.
        changed.putpixel((0, 0), (240, 20, 60, 255))
        variant = Sheet("android/mc/17/variant/1", "android", "synthetic",
                        32, 32, 32, 32, mc_id=17, variant=1)
        add_sheet(corpus, variant, changed, keep_image=True)
        report = build_fuzzy_report(corpus)
        validate_fuzzy_report(corpus, report)
        omitted = variant.id + "/cell/0"
        for art in report["artwork_classes"]:
            if art["platform"] == "android":
                self.assertIn(omitted, art["occurrences"])
                art["occurrences"].remove(omitted)
        for candidate in report["fuzzy_candidates"]:
            if omitted in candidate["destination_occurrences"]:
                candidate["destination_occurrences"].remove(omitted)
        report["tile_occurrences"] = [tile for tile in report["tile_occurrences"] if tile["id"] != omitted]
        with self.assertRaisesRegex(ValueError, "projected-equal native alternatives"):
            validate_fuzzy_report(corpus, report)

    def test_projection_and_descriptor_versions_are_explicit(self):
        for field in ("android_projection", "descriptor_version"):
            corpus, report = fixture()
            report["policy"][field] = "unknown"
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_no_fuzzy_scores_are_recomputed_or_promoted(self):
        corpus, report = fixture()
        report["fuzzy_candidates"][0]["score"] = .123
        before = copy.deepcopy(report)
        validate_fuzzy_report(corpus, report)
        self.assertEqual(before, report)

    def test_invalid_confidence_and_similarity_values_are_rejected(self):
        for field, values in (("confidence", ("HIGH", None, [], True)),
                              ("score", (True, -.01, 1.01, 10**1000, ".94", float("inf"), float("nan")))):
            for value in values:
                corpus, report = fixture()
                report["fuzzy_candidates"][0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    validate_fuzzy_report(corpus, report)

    def test_ambiguity_and_search_flags_must_be_literal_booleans(self):
        for field in ("ambiguous_rank", "search_incomplete"):
            for value in (0, 1, None, "false"):
                corpus, report = fixture()
                report["fuzzy_candidates"][0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    validate_fuzzy_report(corpus, report)

    def test_occurrence_identity_must_preserve_grouped_and_rank_ambiguity(self):
        for kind in ("unknown", "grouped", "rank"):
            corpus, report = fixture(duplicates=2 if kind == "grouped" else 1)
            candidate = report["fuzzy_candidates"][0]
            candidate["occurrence_identity"] = "UNKNOWN" if kind == "unknown" else "unique_in_retrieved_candidates_only"
            if kind == "rank": candidate["ambiguous_rank"] = True
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_saved_manual_assessment_cannot_hide_or_invent_context(self):
        for field, value in (("manual_conflict", True), ("support_types", ["manual_override"]),
                             ("saved_remaps", [{"record": {"flip_h": False}}]),
                             ("shared_exact_drawing_support", 100)):
            corpus, report = fixture()
            report["fuzzy_candidates"][0]["manual_assessment"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_current_raw_manual_recipe_is_reassessed_without_mutating_it(self):
        corpus, _ = fixture()
        source = next(sheet for sheet in corpus.sheets if sheet.chapter == "A")
        source.metadata["android_mapping"] = mapping_evidence("A", 0, 0, {},
            {"entries": {"A": {"0": {"mc_id": 17, "variant": 0}}}})
        corpus.manual_evidence = {"custom_palettes.json": {"builds": {"A": {"0": {"0": {
            "cell_map": {"0,0": {"mobile_col": 0, "mobile_row": 0, "flip_h": True}}}}}}}}
        report = copy.deepcopy(build_fuzzy_report(corpus))
        before = copy.deepcopy(corpus.manual_evidence)
        validate_fuzzy_report(corpus, report)
        candidate = next(candidate for candidate in report["fuzzy_candidates"]
                         if candidate["source_query"].startswith("fuzzy_query/A/")
                         and candidate["method"] == "ANDROID_PROJECTED_EXACT")
        candidate["manual_assessment"]["saved_remaps"][0]["record"]["flip_h"] = False
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)
        self.assertEqual(corpus.manual_evidence, before)

    def test_manual_conflict_cannot_be_hidden_or_promoted(self):
        for kind in ("hidden", "confidence", "action"):
            corpus, _ = fixture()
            source = next(sheet for sheet in corpus.sheets if sheet.chapter == "A")
            source.metadata["android_mapping"] = mapping_evidence("A", 0, 0, {},
                {"entries": {"A": {"0": {"mc_id": 99}}}})
            report = build_fuzzy_report(corpus)
            validate_fuzzy_report(corpus, report)
            candidate = next(candidate for candidate in report["fuzzy_candidates"]
                             if candidate["source_query"].startswith("fuzzy_query/A/")
                             and candidate["method"] == "ANDROID_PROJECTED_EXACT")
            self.assertTrue(candidate["manual_assessment"]["manual_conflict"])
            if kind == "hidden": candidate["manual_assessment"]["manual_conflict"] = False
            elif kind == "confidence": candidate["confidence"] = "MEDIUM"
            else: candidate["action"] = "review_only"
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, report)

    def test_review_action_cannot_invent_a_manual_conflict(self):
        corpus, report = fixture()
        report["fuzzy_candidates"][0]["action"] = "retained_manual_answer_review_required"
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)

    def test_malformed_modes_schemas_and_record_lists_fail_with_value_error(self):
        corpus, report = fixture()
        for changed in (None, [], {**report, "mode": "map-context"},
                        {**report, "schema_version": True}, {**report, "schema_version": 4},
                        {**report, "milestone": 6}, {**report, "fuzzy_candidates": None},
                        {**report, "sources": [None]}):
            with self.subTest(changed=type(changed).__name__), self.assertRaises(ValueError):
                validate_fuzzy_report(corpus, changed)

    def test_malformed_source_roles_and_candidate_methods_raise_value_error(self):
        corpus, report = fixture(real_sources=True)
        report["sources"][0]["role"] = []
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)
        corpus, report = fixture()
        report["fuzzy_candidates"][0]["method"] = []
        with self.assertRaises(ValueError): validate_fuzzy_report(corpus, report)


if __name__ == "__main__": unittest.main()
