"""Regression tests for layout ownership, coordinate order and visual review."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image

from ffd.character_workshop.core import validate_review
from ffd.character_workshop.inventory import collect
from ffd.character_workshop.mask_review import load_sheet, previews
from ffd.character_workshop.native_layout import NativeLayouts
from ffd.effects.archive import AnmRecord
from ffd.mobile.field_chara import build_record, build_section


class NativeTests(unittest.TestCase):
    def test_mobile_binding_is_palette_and_slot_specific(self):
        boot = b"fixture boot"
        section = build_section([build_record([(2, 4, 3, 5, 0), (0, 0, 4, 4, 1),
                                               (7, 7, 3, 3, 0)], [], (0, 7))])
        user = {"sheet": 6, "palette": 1, "record": 0, "id": 5}
        with (patch("ffd.mobile.field_chara.anim_section", return_value=section),
              patch("ffd.mobile.field_chara.chara_set_users", return_value=[user])):
            resolver = NativeLayouts("mobile", {"boot_data.dat": boot}, self.fail)
            layout = resolver.resolve({"entry": 6, "palette": 1}, (9, 9))
            self.assertEqual(list(layout["frames"]), [(2, 4, 5, 9)])
            self.assertEqual(layout["status"], "native")
            self.assertEqual(layout["excluded_rectangles"], 2)
            self.assertIsNone(resolver.resolve({"entry": 6, "palette": 0}, (9, 9)))

    def test_android_event_palette_fallback_and_engine_order(self):
        first = AnmRecord(sprites=[[0, 9, 3, 6, 4]]).build()
        second = AnmRecord(sprites=[[0, 1, 21, 6, 4]]).build()
        field = struct.pack("<3I", 2, 12, 12+len(first)) + first + second
        # A map chara names model 8 palette 4, which the engine loads from palette 0.
        event = bytearray(0x41)
        event[0x2c], event[0x2d] = 8, 4
        chunk = b"\0\0\0\0\x01" + event
        files = {"field_anm.dat": field, "fldchr8_0.png": b"",
                 "mpkh0.dat": b"", "mpk0_0.dat": chunk}
        with patch("ffd.character_workshop.native_layout.parse_mpkh_index",
                   return_value=[[(13, 0, len(chunk))]]):
            resolver = NativeLayouts("android", files, self.fail)
        layout = resolver.resolve({"member": "fldchr8_0.png"}, (24, 24))
        self.assertEqual(list(layout["frames"]), [(9, 3, 15, 7)])
        self.assertEqual(layout["status"], "native")
        self.assertIn("map 13", layout["records"][0]["owners"][0])
        fallback = resolver.resolve({"member": "fldchr23_0.png"}, (256, 512))
        self.assertEqual(fallback["status"], "native_template")


class ReviewTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root_path = Path(sandbox.name)
        self.source = self.root_path / "source"
        self.source.mkdir()
        self.png = self.source / "custom.png"
        img = Image.new("RGBA", (6, 6))
        img.putpixel((1, 1), (255, 0, 0, 90))
        img.putpixel((4, 4), (0, 0, 255, 255))
        img.save(self.png)
        asset = collect(custom=[self.source])["assets"][0]
        self.report = collect(custom=[self.source],
                              layouts={asset["id"]: {"frames": [[1, 1, 6, 6]], "evidence": "test crop"}})
        self.asset = self.report["assets"][0]
        self.path = self.root_path / "census.json"
        self.path.write_text(json.dumps(self.report), encoding="utf-8")

    def test_preview_keeps_source_alpha_and_rejects_stale_source(self):
        source, overlay, isolated = previews(load_sheet(self.asset), self.asset["candidates"][0])
        self.assertEqual(source.getpixel((0, 0)), isolated.getpixel((0, 0)))
        self.assertEqual(isolated.getpixel((3, 3)), (0, 0, 0, 0))
        self.assertNotEqual(source.getpixel((0, 0)), overlay.getpixel((0, 0)))
        self.assertEqual(source.getpixel((3, 3)), overlay.getpixel((3, 3)))
        self.png.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            load_sheet(self.asset)

    def test_workbench_opens_census_and_exports_selected_review(self):
        import tkinter as tk
        from ffd.gui_core.app import FFDApp
        from ffd.character_workshop.tab import CharacterWorkshopTab

        try:
            app = FFDApp()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        def close_app():
            app.update_idletasks()
            for job in app.tk.splitlist(app.tk.call("after", "info")):
                app.after_cancel(job)
            app.destroy()

        self.addCleanup(close_app)
        app.withdraw()
        tab = app.open_view(CharacterWorkshopTab)
        self.assertIsNotNone(tab)
        tab.read_report(self.path)
        self.assertEqual(len(tab.photos), 3)
        tab.mask_box.current(1)
        tab.select_mask()
        tab.reviewer.insert(0, "Fixture reviewer")
        tab.decision.set("needs_changes")
        tab.note.insert(0, "Fixture decision")
        output = self.root_path / "review.json"
        with patch("ffd.character_workshop.tab.filedialog.asksaveasfilename", return_value=str(output)):
            tab.save_review()
            review = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(review["candidate_id"], self.asset["candidates"][1]["id"])
            self.assertTrue(validate_review(self.report, review))
            tab.save_review()
            self.assertIn("Cannot save", tab.status.get())
        self.assertEqual(review, json.loads(output.read_text(encoding="utf-8")))
