"""Headless context pipeline, source safety and fresh attribute provenance."""
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.tileset_genealogy.context_assessment import build_context_assessment
from ffd.tileset_genealogy.context_reporting import write_context_reviews
from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.map_context_sources import capture_android, capture_mobile
from ffd.tileset_genealogy.model import Corpus
from ffd.tileset_genealogy.reporting import json_text, markdown_summary
from tests.test_tileset_genealogy_context_assessment_robustness import _fixture, _confirmed
from tests.test_tileset_genealogy_map_sources import android_source, mobile_source
from tools.tileset_genealogy import main


class TestContextPipeline(unittest.TestCase):
    def test_cli_binds_saved_report_and_independent_manifest(self):
        corpus,mobile,android,_,_ = _fixture()
        saved = build_fuzzy_report(corpus)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            source=root/"fuzzy.json"; manifest=root/"pairs.json"; out=root/"assessment.json"
            source.write_text(json_text(saved),encoding="utf-8")
            manifest.write_text(json.dumps(_confirmed(mobile,android)),encoding="utf-8")
            before={p:p.read_bytes() for p in (source,manifest)}
            with patch("tools.tileset_genealogy.collect",return_value=corpus) as collect:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["assess-context","--sp","A.sp","--obb",str(root/"android"),
                        "--fuzzy-report",str(source),"--map-pairs",str(manifest),"--out",str(out),
                        "--review-dir",str(root/"review")]),0)
                    self.assertEqual(main(["report","--input",str(out)]),0)
            report=json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(collect.call_args.kwargs["map_context"])
            self.assertTrue(collect.call_args.kwargs["keep_images"])
            self.assertEqual(report["summary"]["independent_confirmed_map_pairs"],1)
            self.assertEqual({s["role"] for s in report["sources"]},{"saved_fuzzy_report","independent_map_confirmation"})
            self.assertEqual(before,{p:p.read_bytes() for p in before})
            self.assertTrue(out.with_suffix(".md").exists())
            self.assertTrue((root/"review/index.json").exists())

    def test_review_drafts_never_attest_independence(self):
        corpus,_,_,_,_=_fixture()
        report=build_context_assessment(corpus,build_fuzzy_report(corpus))
        with tempfile.TemporaryDirectory() as td:
            artifacts=write_context_reviews(report,corpus,Path(td),1)
            draft=json.loads((Path(td)/"independent-map-review-proposals.json").read_text())
            self.assertTrue(draft["pairs"])
            for pair in draft["pairs"]:
                self.assertIs(pair["confirmed"],False)
                self.assertIs(pair["independent_of_tile_matching"],False)
                self.assertEqual(pair["review_reference"],"")
            self.assertEqual(len(artifacts),1)
            self.assertFalse(artifacts[0]["independent_confirmed_map"])
            with Image.open(Path(td)/artifacts[0]["file"]) as image:
                self.assertEqual(image.size,(960,770))

    def test_no_layout_mode_does_not_run_automatic_matcher(self):
        corpus,_,_,_,_=_fixture()
        saved=build_fuzzy_report(corpus)
        with patch("ffd.tileset_genealogy.context_assessment.build_map_context_report",side_effect=AssertionError("automatic matching")):
            report=build_context_assessment(corpus,saved,include_unconfirmed=False)
        self.assertFalse(report["map_review_proposals"])
        self.assertFalse(report["occurrence_observations"])

    def test_no_readable_maps_is_unassessed_not_rejection(self):
        corpus,_,_,_,_=_fixture()
        saved=build_fuzzy_report(corpus)
        corpus.map_data.clear()
        report=build_context_assessment(corpus,saved)
        self.assertEqual(report["candidate_assessments"][0]["status"],"NO_INDEPENDENT_MAP_EVIDENCE")
        self.assertIn("unobserved, not rejection",markdown_summary(report))

    def test_missing_attribute_count_cannot_provide_static_support(self):
        corpus,mobile,android,_,_=_fixture()
        saved=build_fuzzy_report(corpus)
        del mobile.slots[0]["attribute_cell_count"]
        report=build_context_assessment(corpus,saved,_confirmed(mobile,android))
        self.assertEqual(report["candidate_assessments"][0]["status"],"UNVERIFIED_BASE_CELL_OBSERVATIONS_ONLY")

    def test_malformed_independent_basis_is_a_clear_error(self):
        corpus,mobile,android,_,_=_fixture()
        saved=build_fuzzy_report(corpus)
        with self.assertRaises(ValueError):
            build_context_assessment(corpus,saved,_confirmed(mobile,android,identity_basis=[]))

    def test_current_attribute_blob_hash_is_retained(self):
        for reader,files in ((capture_mobile,mobile_source()),(capture_android,android_source())):
            corpus=Corpus()
            reader(corpus,files,"A") if reader is capture_mobile else reader(corpus,files)
            expected=hashlib.sha256(files["capk.dat"]).hexdigest()
            for m in corpus.map_data.values():
                self.assertEqual(m.metadata()["attribute_source_sha256"],expected)

    def test_missing_attribute_blob_hash_is_unknown(self):
        files=mobile_source(); del files["capk.dat"]
        corpus=Corpus(); capture_mobile(corpus,files,"A")
        self.assertIsNone(next(iter(corpus.map_data.values())).metadata()["attribute_source_sha256"])

    def test_cli_cannot_overwrite_saved_input_or_write_inside_source_folder(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); source=root/"fuzzy.json"
            source.write_text("{}",encoding="utf-8")
            before=source.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                main(["assess-context","--sp","A.sp","--fuzzy-report",str(source),"--out",str(source)])
            self.assertEqual(before,source.read_bytes())
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                main(["assess-context","--sp-dir",str(root),"--fuzzy-report",str(source),
                      "--out",str(root.parent/"safe.json"),"--review-dir",str(root/"unsafe")])
            self.assertFalse((root/"unsafe").exists())

    def test_confirmed_manifest_order_is_semantically_deterministic(self):
        corpus,mobile,android,_,_=_fixture()
        other=copy.deepcopy(android);other.id="android/mpkh/9/pack/0/map/4"
        corpus.map_data[other.id]=other
        saved=build_fuzzy_report(corpus)
        manifest=_confirmed(mobile,android)
        manifest["pairs"]+=_confirmed(mobile,other)["pairs"]
        first=json_text(build_context_assessment(corpus,saved,manifest))
        manifest["pairs"].reverse()
        self.assertEqual(first,json_text(build_context_assessment(corpus,saved,manifest)))


if __name__ == "__main__":
    unittest.main()
