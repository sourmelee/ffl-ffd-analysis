"""Synthetic external sheets only. No local game data is needed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from PIL import Image

from ffd.ports.model import PortItem, PortSet, save_portset
from ffd.recreation import remaster as R


class ExternalReferences(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sp = self.root / "sample.sp"
        self.sp.write_bytes(b"synthetic")
        self.catalog = self.root / "catalog.json"
        save_portset(PortSet([]), self.catalog)
        self.folder = self.root / "characters"
        self.folder.mkdir()
        (self.folder / "RECREATIONS.txt").write_text("190_00.png: drawn\n")
        (self.folder / "STAND-INS.txt").write_text("")
        self.image = Image.new("RGBA", (2, 1), "red")
        self.png = self.folder / "190_00.png"
        self.image.save(self.png)
        self.image.save(self.folder / "001_00.png")
        self.local = self.root / "local"
        self.args = dict(directory=self.local, catalog=self.catalog)

    def scan(self):
        gaps = {(190, 0): [(self.sp.name, R.digest(self.sp.read_bytes()), 2, ["test"], [(0, 0, 2, 1, 0)])]}
        sources = [dict(file=self.sp.name, sha256=R.digest(self.sp.read_bytes()))]
        with patch.object(R, "mobile_evidence", return_value=(sources, {}, gaps, {})):
            report = R.scan(self.folder, self.root, self.root, self.catalog, [])
        self.assertEqual(report["rows"][0]["target"], "fldchr190_0")
        return report, report["rows"][0]

    def test_partial_donor_and_palette_rule(self):
        animation = SimpleNamespace(sprites=[(0, 0, 2, 1, 0), (0, 1, 2, 1, 0)])
        layouts = SimpleNamespace(record=lambda *_: animation, owners={(1, 0): {("boot_data.dat", 1): set()}})
        donor = Image.new("P", (2, 1), 1)
        donor.putpalette([0, 0, 0, 255, 0, 0])
        regions = {}
        R.add_regions(regions, donor, dict(entry=1, palette=0), layouts)
        image = Image.new("RGBA", (2, 2))
        image.paste(self.image)
        def comparison():
            check = R.region_evidence(image, regions)[0]
            self.assertEqual(check["visible"], 1)
            return check["parts"][0]["comparison"]
        self.assertEqual(comparison(), "exact visible pixels")
        image.paste("blue", (0, 0, 2, 1))
        self.assertEqual(comparison(), "palette consistent")
        image.putpixel((0, 0), (255, 0, 0, 255))
        self.assertEqual(comparison(), "same silhouette only")
        self.assertEqual(R.region_evidence(image, regions)[0]["parts"][0]["silhouette_only_entries"], [1])
        image.putpixel((0, 0), (255, 0, 0, 0))
        self.assertEqual(comparison(), "different silhouette")

    def test_explicit_decision_then_separate_link(self):
        before = self.catalog.read_bytes()
        report, row = self.scan()
        R.save_report(report, self.root / "report.json")
        binding = row["missing_bindings"][0]
        with self.assertRaises(ValueError):
            R.trainman_link(report, row, binding, **self.args)
        with self.assertRaises(ValueError):
            R.decide(report, row, "accept-reference", "", "reason", **self.args)
        R.decide(report, row, "accept-reference", "test", "reason", **self.args)
        self.assertFalse((self.local / "trainman").exists())
        with self.assertRaises(FileExistsError):
            R.decide(report, row, "reject", "test", "reason", **self.args)
        link = R.trainman_link(report, row, binding, **self.args)
        crc, png_crc = zlib.crc32(self.sp.read_bytes()), zlib.crc32(self.png.read_bytes())
        self.assertEqual(link.name, f"{crc}-190-0-2.ftref")
        self.assertEqual(link.read_bytes(), f"FTREF1 reviewed {crc} 190 0 2 {png_crc}\n{self.png.resolve()}\n".encode())
        self.assertEqual(before, self.catalog.read_bytes())
        self.sp.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "Scratchpad changed"):
            R.trainman_link(report, row, binding, **self.args)

    def test_protected_and_stale(self):
        item = PortItem(kind="picture", source={}, target={"stem": "fldchr190_0"}, enabled=True, id="old")
        save_portset(PortSet([item]), self.catalog)
        report, row = self.scan()
        self.assertEqual(row["protected"], ["old"])
        R.decide(report, row, "accept-reference", "test", "reason", **self.args)
        with self.assertRaisesRegex(ValueError, "unprotected"):
            R.trainman_link(report, row, row["missing_bindings"][0], **self.args)
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            R.validate(report, dict(row, protected=[]), self.catalog)
        self.image.transpose(Image.Transpose.FLIP_LEFT_RIGHT).convert("RGB").save(self.png)
        with self.assertRaisesRegex(ValueError, "Sheet changed"):
            R.validate(report, row, self.catalog)
        self.assertEqual(R.review_state(self.scan()[1], self.local), "pending")
        save_portset(PortSet([]), self.catalog)
        with self.assertRaisesRegex(ValueError, "Catalog changed"):
            R.validate(report, row, self.catalog)

    def test_changed_provenance(self):
        report, row = self.scan()
        (self.folder / "RECREATIONS.txt").write_text("190_00.png: corrected source\n")
        with self.assertRaisesRegex(ValueError, "Provenance changed"):
            R.decide(report, row, "accept-reference", "test", "reason", **self.args)

    def test_prior_match_requires_approved_source_and_exact_pixels(self):
        source = {"slot": "Postgame", "pack": "chpk.dat", "entry": 4, "palette": 1}
        item = PortItem(kind="picture", source=source, target={"stem": "fldchr190_0"},
                        enabled=True, id="known")
        save_portset(PortSet([item]), self.catalog)
        report, row = self.scan()
        conversions = R.prior_conversions(self.catalog, self.root / "feedback", [])
        self.assertEqual(R.queue_review(row, conversions, self.local)[0], "conversion covered")
        donor = dict(slot="ChapterGladiatorHall.sp", entry=4, palette=1)
        exact = dict(row, donors=[donor], comparison="exact visible pixels")
        self.assertEqual(R.queue_review(exact, conversions, self.local)[0], "approved match")
        recolored = dict(exact, comparison="palette consistent")
        self.assertEqual(R.queue_review(recolored, conversions, self.local)[0], "conversion covered")
        wrong_palette = dict(exact, donors=[dict(donor, palette=0)])
        self.assertEqual(R.queue_review(wrong_palette, conversions, self.local)[0], "conversion covered")
        R.decide(report, row, "needs-changes", "tester", "check alignment", **self.args)
        self.assertEqual(R.queue_review(exact, conversions, self.local),
                         ("needs-changes", "tester · check alignment"))

    def test_saved_verdicts_match_draft_source_and_honor_keep_android(self):
        feedback = self.root / "feedback"
        feedback.mkdir()
        draft = self.root / "draft.json"
        item = PortItem(kind="character", source={"slot": "Chapter 1", "pack": "chpk.dat", "entry": 4},
                        target={"id": 190}, enabled=False, id="draft")
        save_portset(PortSet([item]), draft)
        _, row = self.scan()
        row = dict(row, donors=[dict(slot="Chapter1.sp", entry=4, palette=0)], comparison="exact visible pixels")
        decision = dict(asset=row["target"], candidate="recipe-draft", recipe="draft", decision="confirm")
        file = feedback / "review.json"
        (feedback / "unrelated.json").write_text("[]", encoding="utf-8")
        file.write_text(json.dumps(dict(format="fforacle-asset-review", assets=[decision])), encoding="utf-8")
        self.assertEqual(R.prior_review(row, R.prior_conversions(self.catalog, feedback, [draft]))[0],
                         "previously confirmed")
        keep = dict(decision, candidate="android", decision="keep-android")
        file.write_text(json.dumps(dict(format="fforacle-asset-review", assets=[decision, keep])), encoding="utf-8")
        self.assertEqual(R.prior_review(row, R.prior_conversions(self.catalog, feedback, [draft]))[0], "pending")

    def test_mobile_job_entry_can_feed_a_different_android_target(self):
        source = {"slot": "Postgame", "pack": "chpk.dat", "entry": 190, "palette": 3}
        item = PortItem(kind="character", source=source, target={"id": 40, "variant": 3},
                        enabled=True, id="known")
        save_portset(PortSet([item]), self.catalog)
        report, row = self.scan()
        conversions = R.prior_conversions(self.catalog, self.root / "feedback", [])
        donor = dict(slot="ChapterGladiatorHall.sp", entry=190, palette=3)
        exact = dict(row, donors=[donor], comparison="exact visible pixels")
        state, detail = R.queue_review(exact, conversions, self.local)
        self.assertEqual(state, "approved source")
        self.assertIn("fldchr40_3", detail)
        self.assertEqual(R.prior_review(dict(exact, target="fldchr191_0"), conversions)[0], "pending")
        self.assertEqual(R.prior_review(dict(exact, comparison="palette consistent"), conversions)[0], "pending")
        R.decide(report, row, "needs-changes", "tester", "check alignment", **self.args)
        self.assertEqual(R.queue_review(exact, conversions, self.local)[0], "needs-changes")

    def test_review_queue(self):
        import tkinter as tk
        from ffd.recreation.remaster_view import Review
        report, row = self.scan()
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        with patch.object(R, "prior_conversions", return_value=({}, {}, {})):
            view = Review(root, report)
            root.update()
            self.assertEqual(view.row, row)
            self.assertEqual(view.images[0].photo.width(), 2)
            view.zoom.current(2)
            view.render_previews()
            self.assertEqual((view.images[0].photo.width(), view.images[0].photo.height()), (6, 3))
            self.assertTrue(view.link.instate(["disabled"]))
            view.filter.set("All")
            view.refresh()
            self.assertEqual(len(view.rows), 2)
            view.query.set("absent")
            self.assertIsNone(view.row)
            self.assertTrue(all(b.instate(["disabled"]) for b in view.buttons))

    def test_grouped_decision_is_saved_once_for_duplicate_sheets(self):
        Image.new("RGBA", (2, 1), "blue").save(self.root / "fldchr190_0.png")
        shape, exact, _ = R.pixels(self.image)
        bank = {shape: {exact: [(dict(slot="sample.sp", entry=190, palette=0), None)]}}
        source = dict(file=self.sp.name, sha256=R.digest(self.sp.read_bytes()))
        (self.folder / "Duplicate").mkdir()
        self.image.save(self.folder / "Duplicate/190_00.png")
        with patch.object(R, "mobile_evidence", return_value=([source], bank, {}, {})):
            report = R.scan(self.folder, self.root, self.root, self.catalog, [])
        group, = R.recovered_target_groups(report, ({}, {}, {}), self.local)
        self.assertEqual(len(group["rows"]), 2)
        self.assertEqual(len(group["variants"]), 1)
        R.decide_recovered_target(report, group, "accept-reference", "tester", "same donor", **self.args)
        self.assertEqual(R.review_state(group, self.local / "targets"), "accept-reference")
        self.assertTrue(all(R.review_state(row, self.local) == "pending" for row in group["rows"]))
