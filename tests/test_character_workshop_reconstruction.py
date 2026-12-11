"""Verify reconstruction ranking does not turn evidence into an approval."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image

from ffd.character_workshop.core import analyze_sheet, build_report, digest, review_candidate
from ffd.character_workshop.reconstruction import rank_composites, review_composite
from ffd.character_workshop.tab import default_census
from test_character_recolor import pack_ic


def target_pack():
    # Two distinct components on an 8x8 native sheet: a 2-pixel and a 1-pixel mask.
    header = b"ic\x00\x08\x00\x08\x03" + bytes([0, 0, 0, 10, 20, 30, 50, 60, 70]) + b"\xff"
    return pack_ic(header + bytes([0x11, 0, 0x20, 0] + [0]*28))


class ReconstructionTests(unittest.TestCase):
    def setUp(self):
        from ffd.character_workshop.inventory import collect, decode_member, load_source
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.mobile = self.root / "Chapter1"
        self.android = self.root / "android"
        self.mobile.mkdir()
        self.android.mkdir()
        (self.mobile / "chpk.dat").write_bytes(target_pack())
        unpacked, _, _ = load_source(self.mobile, "mobile")
        rendered = decode_member(unpacked["chpk.dat"],
                                 {"platform": "mobile", "entry": 0, "palette": 0}).convert("RGBA")
        for i, crop in enumerate(((0, 0, 3, 1), (3, 0, 6, 1)), start=1):
            part = rendered.crop(crop).resize((6, 2), Image.Resampling.NEAREST)
            part.save(self.android / f"fldchr{i}_0.png")
        assets = collect([self.mobile], [self.android])["assets"]
        layouts = {a["id"]: {"frames": [[0, 0, *a["size"]]], "evidence": "synthetic layout"} for a in assets}
        self.report = collect([self.mobile], [self.android], layouts=layouts)
        self.reviews = [review_candidate(self.report, c["id"], "accept", "Fixture reviewer", "Synthetic")
                        for a in self.report["assets"] for c in a["candidates"]]

    def test_lossless_android_scale_and_composite_review(self):
        result = rank_composites(self.report, self.reviews)
        self.assertEqual(result["counts"], {"pending_candidate_review": 1})
        proposal = result["targets"][0]["candidates"][0]
        self.assertTrue(proposal["exact_visible_sheet"])
        self.assertEqual(proposal["uncovered_pixels"], 0)
        self.assertEqual({part["donor_scale"] for part in proposal["parts"]}, {2})
        self.assertEqual(len({part["donor_asset"] for part in proposal["parts"]}), 2)
        self.assertEqual(proposal["decision"], "pending")
        decision = review_composite(result, proposal["id"], "accept", "Fixture reviewer", "Synthetic")
        self.assertFalse(decision["promotes_recipe"])
        self.assertEqual(proposal["decision"], "pending")

    def test_unreviewed_stale_and_conflicting_masks_are_excluded(self):
        self.assertEqual(rank_composites(self.report)["counts"], {"no_accepted_target_masks": 1})
        stale = {**self.reviews[0], "report_sha256": "0"*64}
        result = rank_composites(self.report, [stale])
        self.assertEqual(result["review_gaps"]["stale_or_missing_candidate"], 1)
        conflict = {**self.reviews[0], "decision": "reject"}
        result = rank_composites(self.report, [*self.reviews, conflict])
        self.assertEqual(result["review_gaps"]["conflicting_masks"], 1)
        self.assertEqual(result["targets"][0]["candidates"], [])

    def test_catalog_reference_is_separate_and_catalog_bytes_are_preserved(self):
        catalog = self.root / "approved.json"
        contents = {"format": "fforacle-ports", "version": 1, "items": [
            {"id": "test", "kind": "character", "enabled": True,
             "source": {"slot": "Chapter 1", "pack": "chpk.dat", "entry": 0},
             "target": {"id": 1, "variant": 0}}]}
        catalog.write_text(json.dumps(contents), encoding="utf-8")
        before = catalog.read_bytes()
        result = rank_composites(self.report, self.reviews, catalog=catalog)
        self.assertEqual(result["counts"], {"catalog_reference": 1})
        self.assertEqual(result["targets"][0]["catalog_recipes"], ["test"])
        self.assertEqual(result["catalog_sha256"], digest(before))
        self.assertEqual(catalog.read_bytes(), before)

    def test_equal_visible_sheet_is_an_independent_baseline(self):
        image = Image.new("RGBA", (8, 8), "red")
        provenance = {"source": "synthetic", "source_sha256": "a"*64, "member_sha256": "b"*64,
                      "namespace": "original"}
        mobile = analyze_sheet(image, {**provenance, "platform": "mobile", "member": "chpk.dat",
                                       "entry": 0, "palette": 0})
        android = analyze_sheet(image, {**provenance, "platform": "android", "member": "fldchr1_0.png"})
        result = rank_composites(build_report([mobile, android]))
        self.assertEqual(result["targets"][0]["exact_android_sheets"], [android["id"]])
        self.assertEqual(result["counts"], {"exact_android_sheet": 1})

    def test_default_census_prefers_explicit_filename_then_latest_native(self):
        old = self.root / "character_workshop_native_census_2026-11-02.json"
        new = self.root / "character_workshop_native_census_2026-12-11.json"
        preferred = self.root / "character_workshop_census.json"
        self.assertIsNone(default_census(self.root))
        old.touch()
        new.touch()
        self.assertEqual(default_census(self.root), new)
        preferred.touch()
        self.assertEqual(default_census(self.root), preferred)
