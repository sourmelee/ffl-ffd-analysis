"""Verify source-role evidence, review binding and the Creator entry point."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ffd.character_workshop.core import SCHEMA, analyze_sheet, digest, identity
from ffd.character_workshop.source_references import ReferenceIndex

SOURCE_HASH = digest(b"source")


class SourceReferenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "census.json"
        self.reviews = self.root / "reviews"
        self.sheet = Image.new("RGBA", (16, 8), (54, 91, 145, 255))
        assets = [self.fixture("mobile"), self.fixture("android"), self.fixture("mobile", "custom")]
        self.report = {"schema": SCHEMA, "layout_coverage": {}, "assets": assets,
                       "sources": [{"platform": a["provenance"]["platform"],
                                    "namespace": a["provenance"]["namespace"],
                                    "path": a["provenance"]["source"], "sha256": SOURCE_HASH}
                                   for a in assets]}
        self.path.write_text(json.dumps(self.report), encoding="utf-8")

    def fixture(self, platform, namespace="original"):
        mobile = platform == "mobile"
        name = "chpk.dat" if mobile else "fldchr13_0.png"
        source = self.root / f"{platform}-{namespace}"
        asset = analyze_sheet(self.sheet, {"platform": platform, "namespace": namespace, "source": str(source),
                                           "member": name, "source_sha256": SOURCE_HASH,
                                           "member_sha256": digest(b"member"), "entry": 3, "palette": 1},
                              frames=((0, 0, 8, 8), (8, 0, 16, 8)), layout_evidence="Test bindings")
        first = "btlanm.dat" if mobile else "btlanm_sp.dat"
        second = "boot_data.dat" if mobile else "field_anm.dat"
        owners = ["mpk1.dat map 9 NPC 2"] if mobile else ["mpk0_1.dat map 11 event 2"]
        asset["layout"]["native"] = {"records": [
            {"member": first, "binding": "source_record", "rectangles": 1, "record": 4,
             "owners": ["chara_set member 0", "status model, chara_set member 2"]},
            {"member": second, "binding": "source_record", "rectangles": 1, "record": 5, "owners": owners},
            {"member": second, "binding": "template", "rectangles": 1, "record": 6,
             "owners": ["mpk2.dat map 11 NPC 3"]},
        ]}
        for frame, member, number in zip(asset["layout"]["frames"], (first, second), (4, 5)):
            frame["native_refs"] = [{"member": member, "record": number, "sprite": 0}]
        return asset

    def index(self):
        return ReferenceIndex(self.report, self.path, self.reviews)

    def test_native_ownership_scopes_frames_and_excludes_custom(self):
        index = self.index()
        rows = list(index.appearances.values())
        self.assertEqual(len(rows), 4)
        self.assertEqual([(row.platform, row.frames[0]["index"])
                          for row in index.search("Sol", role="party")], [("android", 0), ("mobile", 0)])
        self.assertEqual([(row.platform, row.frames[0]["index"])
                          for row in index.search(role="npc")], [("mobile", 1)])
        self.assertEqual(len(list(index.search("event 2", role="map_actor", platform="android"))), 1)
        self.assertFalse(list(index.search("Dusk")))
        self.assertTrue(all(len(row.masks) == 1 for row in rows))

    def test_decisions_require_explicit_human_input_and_fresh_source(self):
        index = self.index()
        npc = next(index.search(role="npc"))
        mask = next(iter(npc.masks))
        self.assertEqual(index.state(npc, mask), "pending")
        with self.assertRaisesRegex(ValueError, "reviewer"):
            index.save(npc.key, mask, "accept", "", "Visible region")
        with patch("ffd.character_workshop.source_references.load_sheet", side_effect=ValueError("source changed")):
            with self.assertRaisesRegex(ValueError, "source changed"):
                index.save(npc.key, mask, "accept", "Reviewer", "Visible region")
        self.assertFalse(self.reviews.exists())
        original = self.path.read_bytes()
        with patch("ffd.character_workshop.source_references.load_sheet", return_value=self.sheet):
            decision = index.save(npc.key, mask, "accept", "Reviewer", "Visible region")
            with self.assertRaisesRegex(ValueError, "already exists"):
                index.save(npc.key, mask, "reject", "Reviewer", "Changed mind")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(index.state(npc, mask), "accept")
        self.assertEqual(len(list(index.search(state="accept"))), 1)
        with patch("ffd.character_workshop.source_references.load_source", return_value=({}, SOURCE_HASH, "test")):
            coverage = index.coverage()
        self.assertEqual(len(coverage["sources"]), 2)
        self.assertEqual(coverage["sources"][0]["roles"]["npc"]["accept"], 1)
        other = json.loads(decision.read_text(encoding="utf-8"))
        other["decision"] = "reject"
        conflict = self.reviews / f"reference-{identity(other)}.json"
        conflict.write_text(json.dumps(other), encoding="utf-8")
        index.reload()
        self.assertEqual(index.state(npc, mask), "conflict")
        conflict.unlink()
        npc.masks[mask]["pixel_count"] -= 1
        fresh = self.index()
        self.assertEqual(fresh.invalid, 1)
        self.assertEqual(fresh.state(npc, mask), "pending")

    def test_creator_opens_reference_queue_and_draws_outline(self):
        import tkinter as tk

        from ffd.character_workshop.creator_view import CreatorView
        from ffd.character_workshop.source_reference_view import SourceReferenceView

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        creator = CreatorView(root, output_dir=self.root, reference_context=lambda: (self.report, self.path))
        creator.open_references()
        view = next(child for child in creator.winfo_children() if isinstance(child, SourceReferenceView))
        view.role.set("NPCs")
        view.refresh()
        row, = view.results.get_children()
        with patch("ffd.character_workshop.source_reference_view.load_sheet", return_value=self.sheet):
            view.results.selection_set(row)
            root.update()
        self.assertEqual(view.appearance.role, "npc")
        self.assertIn("NPC 2", view.evidence.get())
        self.assertEqual(len(view.photos), 1)
        self.assertEqual(str(view.save_button.cget("state")), "normal")
        self.assertFalse(creator.character.equipped)


if __name__ == "__main__":
    unittest.main()
