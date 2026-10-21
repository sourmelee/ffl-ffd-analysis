"""Pipeline, source protection, cache recovery and headless fuzzy review tests."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.tileset_genealogy.fuzzy import build_fuzzy_report
from ffd.tileset_genealogy.fuzzy_descriptors import DescriptorCache, describe
from ffd.tileset_genealogy.reporting import json_text, markdown_summary
from ffd.tileset_genealogy.fuzzy_reporting import write_fuzzy_reviews
from ffd.tileset_genealogy.model import Corpus
from tests.test_tileset_genealogy import sheet, mapping_evidence
from tests.test_tileset_genealogy_fuzzy_robustness import (
    android_sheet, candidates_for, corpus_pair, drawing, query_for, recolour, redraw,
)
from tools.tileset_genealogy import main


class TestFuzzyPipeline(unittest.TestCase):
    def test_mobile_candidates_exist_before_android_exact_proposals(self):
        c = corpus_pair()
        android_sheet(c, drawing())
        r = build_fuzzy_report(c)
        q = query_for(r, "A")
        self.assertEqual(candidates_for(r, q)[0]["method"], "FUZZY_MOBILE")
        self.assertEqual(candidates_for(r, q, "android")[0]["method"], "ANDROID_PROJECTED_EXACT")
        self.assertEqual(candidates_for(r, q)[0]["provenance_if_used"], "UNKNOWN")
        self.assertEqual(candidates_for(r, q, "android")[0]["provenance_if_used"], "ANDROID_DERIVED")

    def test_projected_recolour_does_not_become_native_mobile_palette(self):
        c = Corpus()
        sheet(c, "A", [drawing()])
        android_sheet(c, recolour(drawing()))
        r = build_fuzzy_report(c)
        candidate = candidates_for(r, query_for(r, "A"), "android")[0]
        self.assertEqual(candidate["method"], "ANDROID_PROJECTED_RECOLOUR")
        self.assertEqual(candidate["provenance_if_used"], "ANDROID_DERIVED")
        self.assertFalse(candidate["exact_target_pixels_recovered"])

    def test_ties_beyond_display_limit_are_explicit(self):
        c = Corpus()
        sheet(c, "A", [drawing()])
        sheet(c, "B", [redraw(colour=(100,130,170,255)), redraw(colour=(101,132,157,255))])
        r = build_fuzzy_report(c, max_candidates=1)
        q = query_for(r, "A")
        self.assertEqual(q["mobile_search"]["omitted_artwork_classes"], 1)
        self.assertTrue(candidates_for(r, q)[0]["ambiguous_rank"])
        self.assertEqual(candidates_for(r, q)[0]["occurrence_identity"], "AMBIGUOUS")

    def test_every_graph_reference_resolves_to_native_provenance(self):
        c = corpus_pair(duplicates=2)
        android_sheet(c, drawing())
        r = build_fuzzy_report(c)
        tiles = {t["id"] for t in r["tile_occurrences"]}
        queries = {q["id"]:q for q in r["unresolved_queries"]}
        for art in r["artwork_classes"]:
            self.assertTrue(set(art["occurrences"]) <= tiles)
        for candidate in r["fuzzy_candidates"]:
            self.assertIn(candidate["source_query"], queries)
            self.assertTrue(set(candidate["destination_occurrences"]) <= tiles)

    def test_missing_images_are_not_a_negative_identity_finding(self):
        c = corpus_pair()
        c.images.clear()
        r = build_fuzzy_report(c)
        self.assertEqual(r["summary"]["queries_without_source_descriptor"], 2)
        self.assertFalse(r["fuzzy_candidates"])
        self.assertTrue(all(q["assessment"] == "NO_SOURCE_DESCRIPTOR" for q in r["unresolved_queries"]))

    def test_manual_seed_miss_is_reported_even_without_fuzzy_edge(self):
        c = Corpus()
        source = sheet(c, "A", [drawing()], mapping=mapping_evidence("A",0,0,{},
            {"entries":{"A":{"0":{"mc_id":17,"variant":0}}}}))
        other = Image.new("RGBA", (16,16))
        other.putdata([(255,255,255,255) if x%2 else (0,0,0,255) for y in range(16) for x in range(16)])
        android_sheet(c, other)
        c.manual_evidence = {"custom_palettes.json":{"builds":{"A":{"0":{"0":{
            "cell_map":{"0,0":{"mobile_col":0,"mobile_row":0,"flip_h":False}}}}}}}}
        r = build_fuzzy_report(c)
        self.assertEqual(r["summary"]["manual_seed_threshold_misses"], 1)
        self.assertEqual(r["manual_seed_validation"][0]["visual_assessment"], "BELOW_THRESHOLD_MANUAL_ANSWER_RETAINED")
        self.assertEqual(source.metadata["android_mapping"]["mc_id"], 17)

    def test_invalid_thresholds_fail(self):
        for kwargs in ({"min_score":float("nan")}, {"min_score":.5}, {"max_candidates":0},
                       {"signature_radius":8}, {"max_bucket":0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_fuzzy_report(corpus_pair(), **kwargs)


class TestFuzzyCacheAndCLI(unittest.TestCase):
    def test_cache_reuses_features_without_rederiving_descriptors(self):
        with tempfile.TemporaryDirectory() as td:
            first = build_fuzzy_report(corpus_pair(), cache_dir=td)
            with patch("ffd.tileset_genealogy.fuzzy_descriptors.describe", side_effect=AssertionError("cache miss")):
                second = build_fuzzy_report(corpus_pair(), cache_dir=td)
            self.assertEqual(json_text(first), json_text(second))

    def test_corrupt_cache_is_disposable(self):
        with tempfile.TemporaryDirectory() as td:
            first = build_fuzzy_report(corpus_pair(), cache_dir=td)
            path = Path(td)/"fuzzy-descriptors-v1.json"
            for content in ("broken", "[]", '{"entries":[],"version":"wrong","sha256":"x"}'):
                path.write_text(content, encoding="utf-8")
                self.assertEqual(json_text(first), json_text(build_fuzzy_report(corpus_pair(), cache_dir=td)))

    def test_native_size_is_required_by_descriptor(self):
        with self.assertRaises(ValueError):
            describe(drawing().resize((32,32)))

    def test_cli_emits_report_and_original_pixel_contact_sheet(self):
        c = corpus_pair()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root/"out.json"
            with patch("tools.tileset_genealogy.collect", return_value=c) as collect:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["fuzzy","--sp","A.sp","--out",str(out),
                        "--mobile-only","--obb",str(root/"not-read"),"--review-dir",str(root/"review")]),0)
                    self.assertEqual(main(["report","--input",str(out)]),0)
            self.assertIsNone(collect.call_args.args[1])
            self.assertTrue(collect.call_args.kwargs["keep_images"])
            r = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(r["mode"],"fuzzy")
            self.assertIn("not historical", markdown_summary(r))
            artifacts = json.loads((root/"review/index.json").read_text())
            self.assertTrue(artifacts)
            self.assertTrue((root/"review"/artifacts[0]["file"]).is_file())
            before = out.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["fuzzy","--sp","A.sp","--out",str(out)])
            self.assertEqual(out.read_bytes(),before)

    def test_cli_refuses_source_side_cache_and_review_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for option in ("--cache-dir","--review-dir"):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(["fuzzy","--sp-dir",str(root),"--obb",str(root),"--out",str(root.parent/"new-fuzzy.json"),
                          option,str(root/"unsafe")])
            self.assertFalse(list(root.iterdir()))


if __name__ == "__main__":
    unittest.main()
