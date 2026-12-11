"""Party pose geometry, review binding, and the real preview workflow."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image

from ffd.character_workshop.core import analyze_sheet, build_report, digest
from ffd.character_workshop.inventory import decode_member, load_source
from ffd.character_workshop.party_poses import analyze, apply_reviews, load_comparison, make_review, read_pose_reviews
from ffd.character_workshop.pose_alignment import Comparison, Pose, PoseGap, android_pose
from ffd.effects.archive import AnmRecord
from ffd.mobile.anim import Anim, Frame, Part, Sequence_
from ffd.sprites.battle_spec import android_frame
from test_character_recolor import pack_ic


class AlignmentTests(unittest.TestCase):
    def test_denominators_include_outside_pixels_and_alpha(self):
        mobile = Image.new("RGBA", (2, 1), (255, 0, 0, 128))
        android = Image.new("RGBA", (2, 1), (255, 0, 0, 128))
        android.putpixel((1, 0), (255, 0, 0, 255))
        model = Comparison(Pose(mobile), Pose(android, 2, 0))
        self.assertEqual(model.score(0, 0)["mobile_uncovered"], 2)
        first = model.rank()[0]
        self.assertEqual((first["dx"], first["dy"], first["overlap"], first["exact_rgba"]), (-2, 0, 2, 1))
        self.assertFalse(first["exact_pose"])
        images = model.previews(-2, 0)
        self.assertEqual(images[-1].getpixel((0, 0)), (112, 221, 130, 255))
        self.assertEqual(images[-1].getpixel((1, 0)), (245, 196, 74, 255))

    def test_integral_android_transforms_follow_the_existing_preview(self):
        sheet = Image.new("RGBA", (3, 2))
        sheet.putdata([(i*40, 10, 30, 255) for i in range(6)])
        rec = AnmRecord(n_anims=1, sprites=[[0, 0, 0, 3, 2]], anims=[[1, 0, 0, 0]],
                        keys=[[4, 1, 0]], parts=[[0, 4, -2, 0, 0, 0, b"\xff"*4, 0.]])
        for orient in range(8):
            with self.subTest(orient=orient):
                rec.parts[0][5] = orient
                pose = android_pose(rec, sheet, 0, 0)
                legacy = android_frame(rec, sheet, 0, 0)
                x, y = 48+pose.x, 48+pose.y
                self.assertEqual(pose.image.tobytes(),
                                 legacy.crop((x, y, x+pose.image.width, y+pose.image.height)).tobytes())
        rec.sprites[0][0] = 1
        with self.assertRaisesRegex(PoseGap, "secondary_texture_slot"):
            android_pose(rec, sheet, 0, 0)


class PartyStudyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / "study.json"
        self.reviews = self.root / "reviews"
        self.reviews.mkdir()
        self.mobile, self.android = self.root / "ChapterFixture", self.root / "android"
        for directory in (self.mobile, self.android):
            directory.mkdir()
            for name in ("chara_set.dat", "boot_data.dat", "btlanm.dat", "btlanm_sp.dat"):
                (directory / name).write_bytes(name.encode())
        picture = Image.new("P", (2, 2), 1)
        picture.putpalette([0, 0, 0, 200, 30, 10] + [0]*762)
        data = io.BytesIO()
        picture.save(data, format="GIF", optimize=False)
        (self.mobile / "chpk.dat").write_bytes(pack_ic(data.getvalue()))
        Image.new("RGBA", (4, 4), (200, 30, 10, 255)).save(self.android / "fldchr1_0.png")
        self.mrec = Anim([0], [(0, 0, 2, 2, 0)], [Sequence_(0, 0, [Frame(1, [Part(0, 0, 0)])])])
        self.arec = AnmRecord(n_anims=2, sprites=[[0, 0, 0, 4, 4]], anims=[[1, 0, 0, 0], [1, 0, 0, 0]],
                              keys=[[2, 1, 0]], parts=[[0, 3, 0, 0, 0, 0, b"\xff"*4, 0.]])
        appearance = (0, "Fixture", "battle", None, "")
        records = patch("ffd.character_workshop.party_poses._record",
                        side_effect=lambda files, platform, context, number:
                        (self.mrec, "btlanm.dat") if platform == "mobile" else (self.arec, "btlanm_sp.dat"))
        records.start()
        self.addCleanup(records.stop)
        assets, sources = [], []
        for platform, path, member in (("mobile", self.mobile, "chpk.dat"), ("android", self.android, "fldchr1_0.png")):
            files, hash_value, _ = load_source(path, platform)
            provenance = {"platform": platform, "namespace": "original", "source": str(path),
                          "source_sha256": hash_value, "member": member, "member_sha256": digest(files[member])}
            if platform == "mobile":
                # The picture pack has entry 0. Alias this test occurrence to that entry.
                provenance.update(entry=0, palette=0)
            image = decode_member(files[member], provenance)
            assets.append(analyze_sheet(image, provenance))
            sources.append({"path": str(path)})
        look_patcher = patch("ffd.character_workshop.party_poses._looks",
                             side_effect=lambda files, platform: [(appearance, ((0 if platform == "mobile" else 1, 0), 0))])
        look_patcher.start()
        self.addCleanup(look_patcher.stop)
        self.census = build_report(assets, sources)
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text('{"format":"fforacle-ports","version":1,"items":[]}', encoding="utf-8")

    def test_unpaired_keys_and_review_binding(self):
        result = analyze(self.census, catalog=self.catalog)
        pair, = result["pairs"]
        row, missing = pair["poses"]
        self.assertEqual(missing["status"], "android_only_animation")
        self.assertEqual(row["ranked"][0]["dx"], -3)
        self.assertTrue(row["ranked"][0]["exact_pose"])
        self.assertEqual(row["baseline"]["overlap"], 4)
        comparison = load_comparison(pair, row)
        event = make_review(row, comparison, -2, 0, "accept", "Reviewer", "Synthetic offset")
        reranked = analyze(self.census, catalog=self.catalog, reviews=[event], radius=2)
        target = reranked["pairs"][0]["poses"][0]
        self.assertEqual(target["reviewed_score"]["overlap"], 12)
        self.assertFalse(event["promotes_recipe"])
        self.assertFalse(target["reviewed_score"]["exact_pose"])
        apply_reviews(target, comparison, [event, {**event, "offset": [-3, 0]}])
        self.assertEqual(target["review"], "conflict")
        self.assertNotIn("reviewed_score", target)
        (self.android / "chara_set.dat").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "source or native record changed"):
            load_comparison(pair, row)

    def test_visual_preview_saves_offset_for_reranking(self):
        import tkinter as tk
        from ffd.character_workshop.pose_view import PoseView
        from ffd.character_workshop.tab import CharacterWorkshopTab

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        def close_root():
            root.update_idletasks()
            root.destroy()

        self.addCleanup(close_root)
        report = analyze(self.census, catalog=self.catalog)
        self.book.write_text(json.dumps(report), encoding="utf-8")
        with patch("ffd.character_workshop.pose_view.DEFAULT_STUDY", self.root / "absent.json"):
            view = PoseView(root, CharacterWorkshopTab._display)
        view.read_report(self.book, self.reviews)
        self.assertEqual(len(view.images), 4, view.status.get())
        view.set_offset(-3, 0)
        view.reviewer.insert(0, "Fixture reviewer")
        view.decision.set("accept")
        view.note.insert(0, "Reviewed preview")
        view.save()
        events, errors = read_pose_reviews(self.reviews)
        self.assertEqual(errors, [])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["offset"], [-3, 0])
        reranked = analyze(self.census, catalog=self.catalog, reviews=events)
        self.assertEqual(reranked["summary"]["by_context"]["battle"]["accepted_exact_poses"], 1)
