"""Retail-free checks for safe GUI command plans and complete report browsing."""
from __future__ import annotations

import copy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.context_assessment import build_context_assessment
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.gui_model import (
    MODES, ReportDocument, RunRequest, _label, _search_text, plan_run,
)
from ffd.tileset_genealogy.leave_one_out import build_leave_one_out_report
from ffd.tileset_genealogy.map_context import build_map_context_report
from ffd.tileset_genealogy.model import Corpus
from ffd.tileset_genealogy.reporting import json_text
from tests.test_tileset_genealogy import sheet, tile
from tests.test_tileset_genealogy_context_assessment_robustness import _fixture
from tools.tileset_genealogy import ROOT, parser


class TestGenealogyRunPlan(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "retail sources"
        self.inputs.mkdir()
        self.sp = self.inputs / "Chapter 1 & unchanged.sp"
        self.sp.write_bytes(b"synthetic source, not decoded during planning")
        self.android = self.inputs / "main.obb"
        self.android.write_bytes(b"synthetic Android source")
        self.output = self.root / "new reports"
        self.request = RunRequest("analyze", (("User slot 1", str(self.sp)),),
                                  android=str(self.android), output_dir=str(self.output))

    def test_argv_preserves_spaces_without_shell_or_creation(self):
        before = {path: path.read_bytes() for path in (self.sp, self.android)}
        with patch("ffd.tools_view.settings.python_exe", return_value="C:/Python Dir/python.exe"):
            plan = plan_run(self.request)
        self.assertEqual(plan.command[:3], ["C:/Python Dir/python.exe", "-u",
                         str(ROOT / "tools" / "tileset_genealogy.py")])
        self.assertIn(f"User slot 1={self.sp}", plan.command)
        self.assertIn(str(self.android), plan.command)
        args = parser().parse_args(plan.command[3:])
        self.assertEqual(args.command, "analyze")
        self.assertEqual(args.out, plan.report_path)
        self.assertEqual(args.data_dir, ROOT / "data")
        self.assertEqual(args.review_dir, plan.review_dir)
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        self.assertFalse(self.output.exists())

    def test_every_plan_has_fresh_output_names(self):
        first = plan_run(self.request)
        second = plan_run(self.request)
        self.assertNotEqual(first.report_path, second.report_path)
        self.assertNotEqual(first.summary_path, second.summary_path)
        self.assertNotEqual(first.review_dir, second.review_dir)
        self.assertEqual(first.report_path.parent, self.output)

    def test_folder_input_and_unassigned_slot_remain_distinct(self):
        plan = plan_run(replace(self.request, scratchpads=((None, str(self.sp)),),
                                sp_dir=str(self.inputs)))
        args = parser().parse_args(plan.command[3:])
        self.assertEqual(args.sp, [str(self.sp)])
        self.assertEqual(args.sp_dir, self.inputs)

    def test_leave_one_out_keeps_exclusion_and_no_review_flags(self):
        plan = plan_run(replace(self.request, mode="leave-one-out", chapter="Chapter1",
                                mobile_only=True, exact_only=True))
        args = parser().parse_args(plan.command[3:])
        self.assertEqual(args.chapter, ["Chapter1"])
        self.assertTrue(args.mobile_only)
        self.assertNotIn("--exact-only", plan.command)
        self.assertNotIn("--review-dir", plan.command)
        self.assertIsNone(plan.review_dir)

    def test_all_modes_generate_accepted_cli_arguments(self):
        saved = self.root / "saved fuzzy.json"
        saved.write_text("{}", encoding="utf-8")
        manifest = self.root / "independent map review.json"
        manifest.write_text("{}", encoding="utf-8")
        for mode, _ in MODES:
            with self.subTest(mode=mode):
                plan = plan_run(replace(self.request, mode=mode, fuzzy_report=str(saved),
                                        map_pairs=str(manifest), mobile_only=True, exact_only=True))
                args = parser().parse_args(plan.command[3:])
                self.assertEqual(args.command, mode)
                self.assertEqual("--mobile-only" in plan.command, mode in ("fuzzy", "leave-one-out"))
                self.assertEqual("--exact-only" in plan.command, mode in ("inventory", "analyze"))
                self.assertEqual("--map-pairs" in plan.command, mode in ("map-context", "assess-context"))
                self.assertEqual("--fuzzy-report" in plan.command, mode == "assess-context")

    def test_saved_fuzzy_in_output_root_is_allowed_as_read_only_sibling(self):
        self.output.mkdir()
        saved = self.output / "prior-fuzzy.json"
        saved.write_text("{}", encoding="utf-8")
        manifest = self.output / "manual-map-review.json"
        manifest.write_text("{}", encoding="utf-8")
        plan = plan_run(replace(self.request, mode="assess-context", fuzzy_report=str(saved),
                                map_pairs=str(manifest)))
        self.assertNotEqual(plan.report_path, saved)
        self.assertEqual(sorted(path.name for path in self.output.iterdir()),
                         ["manual-map-review.json", "prior-fuzzy.json"])

    def test_existing_cache_is_reused_without_mutation(self):
        cache = self.output / "fingerprint-cache"
        cache.mkdir(parents=True)
        prior = cache / "derived.json"
        prior.write_text("{}", encoding="utf-8")
        plan = plan_run(self.request)
        self.assertIn(str(cache), plan.command)
        self.assertEqual(list(cache.iterdir()), [prior])

    def test_protected_repository_directories_rejected(self):
        for directory in (ROOT / "data", ROOT / "ffd" / "tileset_genealogy", ROOT / "tests",
                          ROOT / "tools", ROOT / "docs", ROOT / ".git", ROOT):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                plan_run(replace(self.request, output_dir=str(directory)))

    def test_source_collection_and_ancestors_rejected(self):
        for directory in (self.inputs, self.inputs / "generated", self.root):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                plan_run(replace(self.request, sp_dir=str(self.inputs), output_dir=str(directory)))

    def test_cache_must_not_contain_an_input(self):
        saved = self.output / "fingerprint-cache" / "prior-fuzzy.json"
        saved.parent.mkdir(parents=True)
        saved.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "cache contains"):
            plan_run(replace(self.request, mode="assess-context", fuzzy_report=str(saved)))

    def test_unknown_mode_and_invalid_inputs_rejected(self):
        changes = ({"mode": "writer"}, {"output_dir": ""}, {"review_limit": -1},
                   {"review_limit": 1.5}, {"sp_dir": str(self.root / "missing")},
                   {"scratchpads": ((None, str(self.root / "missing.sp")),)},
                   {"android": str(self.root / "missing.obb")},
                   {"scratchpads": (("", str(self.sp)),)},
                   {"scratchpads": (("slot=wrong", str(self.sp)),)},
                   {"mode": "assess-context"}, {"mode": "assess-context", "fuzzy_report": str(self.sp.parent)},
                   {"mode": "map-context", "map_pairs": str(self.root / "missing.json")})
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan_run(replace(self.request, **change))

    def test_filename_equals_does_not_silently_become_slot(self):
        path = self.inputs / "source=chapter.sp"
        path.write_bytes(b"not decoded")
        with self.assertRaisesRegex(ValueError, "explicit slot"):
            plan_run(replace(self.request, scratchpads=((None, str(path)),)))
        plan = plan_run(replace(self.request, scratchpads=(("confirmed", str(path)),)))
        self.assertIn(f"confirmed={path}", plan.command)

    def test_android_only_supported_except_held_out_mobile(self):
        android_only = replace(self.request, scratchpads=())
        self.assertEqual(parser().parse_args(plan_run(android_only).command[3:]).command, "analyze")
        with self.assertRaisesRegex(ValueError, "Mobile scratchpad"):
            plan_run(replace(android_only, mode="leave-one-out"))
        with self.assertRaisesRegex(ValueError, "at least one"):
            plan_run(replace(android_only, android=""))


class TestGenealogyReportBrowser(unittest.TestCase):
    def _corpus(self):
        corpus = Corpus()
        sheet(corpus, "First", [tile(i) for i in range(1, 6)])
        sheet(corpus, "Later", [tile(i) for i in (5, 3, 1, 2, 4, 6)])
        return corpus

    def test_all_six_real_builder_schemas_load_without_retail(self):
        corpus = self._corpus()
        context, *_ = _fixture()
        fuzzy = build_fuzzy_report(context)
        reports = (build_report(corpus, inventory_only=True), build_report(corpus),
                   build_leave_one_out_report(corpus), build_map_context_report(context),
                   fuzzy, build_context_assessment(context, fuzzy))
        for report in reports:
            with self.subTest(mode=report["mode"]):
                original = copy.deepcopy(report)
                doc = ReportDocument(report)
                self.assertTrue(doc.summary_text.startswith("#"))
                self.assertIn("Inventory", doc.sections)
                for section in doc.sections:
                    rows = doc.rows(section)
                    self.assertEqual(len(rows), len(doc.sections[section]))
                    if rows:
                        self.assertEqual(json.loads(doc.detail(rows[0])),
                                         json.loads(json_text(rows[0].detail)))
                self.assertEqual(report, original)

    def test_schema_mode_and_malformed_sections_rejected(self):
        valid = build_report(self._corpus())
        for change in ({"schema_version": 999}, {"schema_version": True}, {"schema_version": None},
                       {"mode": "not-genealogy"}, {"summary": []}, {"tile_occurrences": ["bad"]},
                       {"canonical_families": {}}, {"leave_one_out": []},
                       {"existing_evidence": []}, {"summary": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ReportDocument({**valid, **change})
        with self.assertRaisesRegex(ValueError, "JSON object"):
            ReportDocument([])

    def test_utf8_file_read_is_non_mutating(self):
        report = build_report(self._corpus())
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "genealogy.json"
            path.write_text("\ufeff" + json_text(report), encoding="utf-8")
            before = path.read_bytes()
            doc = ReportDocument.load(path)
            self.assertEqual(doc.path, path.resolve())
            self.assertEqual(doc.report, report)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_reordered_and_superset_details_and_references_survive(self):
        report = build_report(self._corpus())
        doc = ReportDocument(report)
        self.assertTrue(doc.rows("Sheet relations", "subset"))
        row = doc.rows("Sheet relations", "subset")[0]
        self.assertIn("matches", row.detail)
        self.assertTrue(row.detail["reordered_unambiguous_pairs"])
        self.assertIs(row.detail, doc.sections["Sheet relations"][0])
        tile = doc.rows("Tiles")[0]
        refs = {row.detail["id"] for row in doc.rows("Tile occurrences")}
        self.assertTrue(set(tile.detail["occurrences"]) <= refs)

    def test_filter_is_case_insensitive_and_all_terms_required(self):
        doc = ReportDocument(build_report(self._corpus()))
        self.assertEqual(doc.rows("Families", "FIRST LATER"), doc.rows("Families"))
        self.assertEqual(doc.rows("Families", "no-such-chapter"), [])
        self.assertEqual(doc.rows("missing"), [])
        rows = doc.rows("Tile occurrences")
        self.assertIs(rows, doc.rows("Tile occurrences"))
        self.assertEqual(len({row.key for row in rows}), len(rows))

    def test_manual_and_provenance_filters_preserve_complete_evidence(self):
        report = build_report(self._corpus())
        evidence = {"id": "candidate/example", "source": "First/cell/1", "destination": "android/mc/17",
                    "confidence": "LOW", "occurrence_identity": "AMBIGUOUS", "requires_review": True,
                    "provenance_if_used": "ANDROID_DERIVED", "evidence_types": ["fuzzy_visual"],
                    "manual_assessment": {"manual_conflict": True, "remap": {"1": 52}},
                    "destination_occurrences": [f"android/mc/17/cell/{i}" for i in range(300)]}
        report["fuzzy_candidates"] = [evidence]
        report["existing_evidence"] = {"cpk_to_mc_overrides.json": {"First": {"3": 17}}}
        doc = ReportDocument(report)
        rows = doc.rows("Fuzzy candidates", "android_derived fuzzy_visual")
        self.assertEqual(len(rows), 1)
        self.assertIn("manual answer retained", rows[0].status)
        self.assertIn("AMBIGUOUS", rows[0].status)
        self.assertIs(rows[0].detail, evidence)
        self.assertEqual(len(json.loads(doc.detail(rows[0]))["destination_occurrences"]), 300)
        self.assertTrue(doc.rows("Existing manual and statistical evidence", "overrides"))

    def test_rows_and_search_are_lazy_compact_and_do_not_duplicate_large_graph(self):
        report = build_report(self._corpus())
        report["fuzzy_candidates"] = [{"id": "large", "provenance_if_used": "ANDROID_DERIVED",
            "destination_occurrences": ["reference-" + str(i) for i in range(10000)]}]
        doc = ReportDocument(report)
        self.assertFalse(doc._rows)
        self.assertFalse(doc._search)
        row = doc.rows("Fuzzy candidates")[0]
        self.assertFalse(doc._search)
        self.assertEqual(doc.rows("Fuzzy candidates", "android_derived"), [row])
        self.assertLessEqual(len(_search_text(row)), 8192 + len(row.label) + len(row.status) + 2)
        cached = doc._search["Fuzzy candidates"]
        with patch("ffd.tileset_genealogy.gui_model._search_text", side_effect=AssertionError("reindex")):
            self.assertEqual(doc.rows("Fuzzy candidates", "reference-1"), [row])
        self.assertIs(doc._search["Fuzzy candidates"], cached)
        self.assertIs(row.detail, report["fuzzy_candidates"][0])

    def test_held_out_tiles_and_palettes_keep_fold_exclusion_evidence(self):
        doc = ReportDocument(build_leave_one_out_report(self._corpus()))
        self.assertEqual(len(doc.rows("Leave-one-out")), 2)
        self.assertTrue(doc.rows("Held-out tiles"))
        fold = doc.rows("Leave-one-out", "First")[0].detail
        self.assertTrue(fold["exclusion"]["chapter_and_source_aliases_excluded_before_indexing"])
        for row in doc.rows("Held-out tiles"):
            self.assertIn(row.detail["target_chapter"], ("First", "Later"))
        self.assertIn("GENUINE_OTHER_MOBILE", doc.detail(doc.rows("Held-out tiles")[0]))

    def test_held_out_donor_groups_are_browsable_with_complete_alternatives(self):
        report = build_leave_one_out_report(self._corpus())
        fold = report["leave_one_out"]["results"][0]
        identifier = list(fold["donor_groups"])[-1]
        self.assertNotEqual(identifier, next(iter(fold["donor_groups"])))
        original = fold["donor_groups"][identifier]
        doc = ReportDocument(report)
        found = doc.find(identifier, target_chapter=fold["target_chapter"])
        self.assertEqual(len(found), 1)
        section, row = found[0]
        self.assertEqual(section, "Held-out donor groups")
        self.assertEqual(row.detail["id"], identifier)
        self.assertEqual(row.detail["target_chapter"], fold["target_chapter"])
        self.assertIs(row.detail["occurrences"], original["occurrences"])
        self.assertEqual(json.loads(doc.detail(row))["occurrences"], original["occurrences"])
        referenced = {r.detail["donor_group"] for r in doc.rows("Held-out tiles")
                      if r.detail["donor_group"] is not None}
        browsable = {r.detail["id"] for r in doc.rows("Held-out donor groups")}
        self.assertEqual(referenced, browsable)

    def test_repeated_donor_group_ids_keep_distinct_fold_context(self):
        doc = ReportDocument(build_leave_one_out_report(self._corpus()))
        rows = doc.rows("Held-out donor groups")
        identifier = rows[0].detail["id"]
        repeats = doc.rows("Held-out donor groups", identifier)
        self.assertEqual({row.detail["target_chapter"] for row in repeats}, {"First", "Later"})
        self.assertEqual(len({row.key for row in repeats}), 2)
        for row in repeats:
            self.assertIn(row.detail["target_chapter"], row.label)
            self.assertEqual(doc.rows("Held-out donor groups", row.key), [row])
            self.assertEqual(doc.find(identifier, row.detail["target_chapter"]),
                             [("Held-out donor groups", row)])

    def test_malformed_donor_group_records_are_rejected(self):
        for invalid in ([], {"group": "not an object"}):
            report = build_leave_one_out_report(self._corpus())
            report["leave_one_out"]["results"][0]["donor_groups"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "donor_groups"):
                ReportDocument(report)

    def test_no_id_row_key_can_be_filtered_and_found(self):
        doc = ReportDocument(build_report(self._corpus()))
        row = doc.rows("Policy and provenance")[0]
        self.assertNotIn("id", row.detail)
        self.assertEqual(doc.rows("Policy and provenance", row.key), [row])
        self.assertEqual(doc.find(row.key), [("Policy and provenance", row)])

    def test_exact_reference_lookup_returns_all_folds_without_building_indexes(self):
        report = build_leave_one_out_report(self._corpus())
        doc = ReportDocument(report)
        identifier = next(iter(report["leave_one_out"]["results"][0]["donor_groups"]))
        with patch("ffd.tileset_genealogy.gui_model._search_text", side_effect=AssertionError("index built")):
            found = doc.find(identifier)
        self.assertEqual(len(found), 2)
        self.assertEqual({row.detail["target_chapter"] for _, row in found}, {"First", "Later"})
        self.assertFalse(doc._rows)
        self.assertFalse(doc._search)
        self.assertEqual(doc.find(found[0][1].key), [found[0]])
        self.assertEqual(doc.find("not-a-reference"), [])
        self.assertFalse(doc._rows)
        self.assertFalse(doc._search)

    def test_fold_scope_preserves_global_occurrence_reference_lookup(self):
        report = build_report(self._corpus())
        identifier = report["tile_occurrences"][0]["id"]
        doc = ReportDocument(report)
        found = doc.find(identifier, target_chapter="Chapter1")
        self.assertEqual(len(found), 1)
        section, row = found[0]
        self.assertEqual(section, "Tile occurrences")
        self.assertEqual(row.detail["id"], identifier)
        self.assertNotIn("target_chapter", row.detail)
        self.assertFalse(doc._rows)
        self.assertFalse(doc._search)

    def test_native_and_canonical_labels_are_readable_without_changing_identity(self):
        mobile = "mobile/Chapter4/cpk/2/entry/13/palette/0/cell/41"
        android = "android/mc/17/variant/2/cell/52"
        examples = (
            ({"id": mobile}, "Chapter4 · CPK2 entry13 · palette0 cell41"),
            ({"id": mobile.rsplit("/cell/", 1)[0]}, "Chapter4 · CPK2 entry13 · palette0"),
            ({"id": android}, "Android mc17 · variant2 cell52"),
            ({"id": android.rsplit("/cell/", 1)[0]}, "Android mc17 · variant2"),
            ({"id": "edge/opaque", "source": mobile, "destination": android},
             "Chapter4 · CPK2 entry13 · palette0 cell41 → Android mc17 · variant2 cell52"),
            ({"id": "tile/" + "abcdef" * 11, "occurrences": [mobile, android]},
             "Tile abcdefabcdef · 2 occurrences"),
        )
        for record, expected in examples:
            with self.subTest(record=record):
                before = copy.deepcopy(record)
                self.assertEqual(_label(record, 0), expected)
                self.assertEqual(record, before)

    def test_fuzzy_labels_resolve_native_queries_and_preserve_manual_status_and_refs(self):
        report = build_report(self._corpus())
        mobile = "mobile/Chapter4/cpk/2/entry/13/palette/0/cell/41"
        android = "android/mc/17/variant/2/cell/52"
        query = {"id": "fuzzy_query/Chapter4/opaquehash", "source_occurrences": [mobile, mobile + "-alternative"]}
        candidate = {"id": "fuzzy_candidate/opaquehash", "source_query": query["id"],
                     "destination_occurrences": [android, android + "-other", android + "-third"],
                     "confidence": "LOW", "occurrence_identity": "AMBIGUOUS",
                     "manual_assessment": {"manual_conflict": True}, "provenance_if_used": "ANDROID_DERIVED"}
        report["unresolved_queries"] = [query]
        report["fuzzy_candidates"] = [candidate]
        before = copy.deepcopy(report)
        doc = ReportDocument(report)
        row = doc.rows("Fuzzy candidates")[0]
        self.assertEqual(row.label, "Chapter4 · CPK2 entry13 · palette0 cell41 (+1 alternative)"
                         " → Android mc17 · variant2 cell52 (+2 alternatives)")
        self.assertIn(candidate["id"], row.key)
        self.assertIs(row.detail, candidate)
        self.assertEqual(doc.find(candidate["id"]), [("Fuzzy candidates", row)])
        self.assertEqual(row.status, "LOW · AMBIGUOUS · ANDROID_DERIVED · manual answer retained")
        self.assertEqual(json.loads(doc.detail(row))["destination_occurrences"], candidate["destination_occurrences"])
        self.assertEqual(report, before)


if __name__ == "__main__":
    unittest.main()
