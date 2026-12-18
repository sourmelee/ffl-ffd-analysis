"""Exercise the local review using synthetic sheets and receipts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.recreation import variant_review as V


class VariantReviewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.draft = self.root / "draft.json"

    def test_palette_indices_and_pose_crops(self):
        donor = Image.new("P", (3, 1))
        donor.putpalette([0, 0, 0, 200, 0, 0, 0, 150, 0])
        donor.putdata([1, 2, 1])
        reference = Image.new("RGBA", (3, 1))
        reference.putdata([(50, 0, 0, 255), (0, 50, 0, 255), (50, 0, 0, 255)])
        android = Image.new("RGBA", (6, 2), "red")
        android.paste("blue", (2, 0, 4, 2))
        frames = [dict(mobile_rect=[x, 0, 1, 1], android_rect=[x*2, 0, 2, 2]) for x in range(3)]
        spec = self.root / "sibling.json"
        spec.write_text(json.dumps(dict(extra_frames=frames)), encoding="utf-8")
        row = dict(target=V.TARGET, path=V.REFERENCE_PATH, sha256="reference", revision="row",
                   android_sha256="android", protected=[])
        report = dict(catalog_sha256="catalog", scratchpads=str(self.root))
        self.draft.write_text(json.dumps({
            "schema": "fforacle.character-conversion-review-draft/1",
            "target": V.TARGET,
            "reference": dict(path=V.REFERENCE_PATH, sha256="reference", review_revision="row"),
            "android_target": dict(sha256="android"),
            "catalog_sha256": "catalog",
            "proposed_source": dict(slot="sample.sp", entry=154, palette=0, sha256="source",
                                    member="boot_data.dat", field_record=29),
            "geometry": dict(sibling_spec=spec.name, sibling_spec_sha256=V.R.digest(spec.read_bytes())),
        }), encoding="utf-8")
        record = SimpleNamespace(sprites=[tuple(frame["mobile_rect"]) + (0,) for frame in frames])
        with (patch.object(V.R, "ROOT", self.root),
              patch.object(V.R, "validate") as validate,
              patch.object(V.R, "review_state", return_value="accept-reference"),
              patch.object(V.R, "inspect_pair", return_value=(reference, android)),
              patch.object(V.R, "load_source", return_value=({"chpk.dat": b""}, "source", "")),
              patch.object(V.R, "entry_image", return_value=donor),
              patch.object(V.R, "NativeLayouts") as layouts):
            layouts.return_value.record.return_value = record
            sha, poses, colors = V.load_evidence(report, row, self.draft)
            validate.assert_called_once_with(report, row, V.R.CATALOG)
            self.assertEqual(sha, V.R.digest(self.draft.read_bytes()))
            self.assertEqual(colors, [(1, ((200, 0, 0), (50, 0, 0))), (2, ((0, 150, 0), (0, 50, 0)))])
            self.assertEqual([pose[2].getpixel((0, 0)) for pose in poses],
                             [(255, 0, 0, 255), (0, 0, 255, 255), (255, 0, 0, 255)])
            reference.putpixel((2, 0), (51, 0, 0, 255))
            with self.assertRaisesRegex(ValueError, "multiple reference colors"):
                V.load_evidence(report, row, self.draft)

    def test_receipt_requires_two_decisions_and_current_draft(self):
        self.draft.write_text("synthetic draft", encoding="utf-8")
        report, row = {}, {}
        args = (report, row, "current", " reviewer ")
        with patch.object(V, "load_evidence", return_value=("current", [], [])) as load:
            with self.assertRaisesRegex(ValueError, "both decisions"):
                V.save_visual_review(*args, "Confirm", "", self.draft)
            with self.assertRaisesRegex(ValueError, "changed"):
                V.save_visual_review(report, row, "stale", "reviewer", "Confirm", "Confirm", self.draft)
            path = V.save_visual_review(*args, "Confirm", "Needs changes", self.draft)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved, dict(target=V.TARGET, draft_sha256="current", reviewer="reviewer",
                                         palette="Confirm", pose_order="Needs changes"))
            self.assertEqual(self.draft.read_text(encoding="utf-8"), "synthetic draft")
            with self.assertRaises(FileExistsError):
                V.save_visual_review(*args, "Confirm", "Confirm", self.draft)
            load.assert_called_with(report, row, self.draft)
