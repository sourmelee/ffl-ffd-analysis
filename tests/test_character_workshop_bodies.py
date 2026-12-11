"""Verify custom body layer composition, project round-trip and editor actions."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image

from ffd.character_workshop.body_project import (CELL, KINDS, LAYERS, TEMPLATE_SCHEMA, BodyProject,
                                                 load_project, load_templates, save_project)


class BlankBodyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pack = self.root / "Pack"
        self.pack.mkdir()
        self.projects = self.root / "projects"
        self.projects.mkdir()
        data = {"schema": TEMPLATE_SCHEMA, "namespace": "custom", "pixel_origin": "original_authored",
                "cell_size": list(CELL), "layer_order_bottom_to_top": list(LAYERS), "sheets": []}
        for kind, (cols, rows) in KINDS.items():
            size = cols*CELL[0], rows*CELL[1]
            body = Image.new("P", size, 0)
            body.putpalette([0, 0, 0, 30, 60, 90] + [0]*762)
            slots = []
            for i in range(cols*rows):
                col, row = i % cols, i // cols
                x, y = col*CELL[0], row*CELL[1]
                body.putpixel((x+4, y+4), 1)
                slots.append({"index": i, "cell": [col, row], "rect": [x, y, x+CELL[0], y+CELL[1]],
                              "facing": "down", "pose": ("idle", "step_a", "step_b")[i%3],
                              "anchors": {"head_top": [4, 4], "hand_near": None}})
            file = f"{kind}.png"
            body.save(self.pack / file, transparency=0)
            data["sheets"].append({"body_type": "standard", "sheet": kind, "grid": [cols, rows],
                                   "size": list(size), "base": file, "slots": slots})
        self.manifest = self.pack / "Anchors.json"
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        self.originals = {p.name: p.read_bytes() for p in self.pack.iterdir()}

    def make_project(self):
        return BodyProject("standard", load_templates(self.manifest)["standard"])

    def test_layer_order_visibility_and_independent_poses(self):
        project = self.make_project()
        red = Image.new("RGBA", (1, 1), "red")
        project.place_artwork("field", 0, "Rear hair", red, 4, 4)
        self.assertEqual(project.composite("field", 0).getpixel((4, 4)), (30, 60, 90, 255))
        project.place_artwork("field", 0, "Front hair", red, 4, 4)
        self.assertEqual(project.composite("field", 0).getpixel((4, 4)), (255, 0, 0, 255))
        self.assertEqual(project.composite("field", 1).getpixel((4, 4)), (30, 60, 90, 255))
        self.assertEqual(project.composite("battle", 0).getpixel((4, 4)), (30, 60, 90, 255))
        project.set_visible("Front hair", False)
        self.assertEqual(project.composite("field", 0).getpixel((4, 4)), (30, 60, 90, 255))
        project.set_visible("Front hair", True)
        project.clear_pose("field", 0, "Front hair")
        self.assertEqual(project.undo(), ("field", "Front hair"))
        self.assertEqual(project.composite("field", 0).getpixel((4, 4)), (255, 0, 0, 255))
        with self.assertRaisesRegex(ValueError, "cross the edge"):
            project.place_artwork("field", 0, "Front hair", red, 16, 0)
        self.assertEqual({p.name: p.read_bytes() for p in self.pack.iterdir()}, self.originals)

    def test_portable_project_hash_and_rejects_replacing_changed_file(self):
        project = self.make_project()
        project.place_artwork("battle", 13, "Clothing", Image.new("RGBA", (1, 1), (255, 0, 0, 125)), 4, 4)
        project.set_visible("Rear hair", False)
        path = self.projects / "fixture.ffbody"
        previous = save_project(project, path)
        loaded, hash_value = load_project(path)
        self.assertEqual(previous, hash_value)
        self.assertEqual(loaded.composite("battle", 13).tobytes(), project.composite("battle", 13).tobytes())
        self.assertEqual(loaded.sheets["field"].poses[0].anchors["head_top"], (4, 4))
        self.assertNotIn("Rear hair", loaded.visible)
        loaded.clear_pose("battle", 13, "Clothing")
        new_hash = save_project(loaded, path, previous_hash=previous)
        self.assertNotEqual(new_hash, previous)
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            save_project(project, path, previous_hash=previous)
        with self.assertRaises(FileExistsError):
            save_project(project, path)

    def test_pack_zip_and_namespace_validation(self):
        archive = self.root / "pack.zip"
        with ZipFile(archive, "w") as file:
            for path in self.pack.iterdir():
                file.write(path, f"Nested/{path.name}")
        self.assertEqual(set(load_templates(archive)["standard"]), {"field", "battle"})
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        data["namespace"] = "original"
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "custom FFOracle"):
            load_templates(self.manifest)
        data["namespace"] = "custom"
        data["sheets"][0]["base"] = "../field.png"
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "inside the pack"):
            load_templates(self.manifest)

    def test_live_editor_brush_png_layers_preview_and_save(self):
        import tkinter as tk
        from ffd.character_workshop.body_editor import BodyEditor, EDITOR_SCALE

        try:
            app = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        app.withdraw()

        def finish():
            app.update_idletasks()
            app.destroy()

        self.addCleanup(finish)
        editor = BodyEditor(app, default_pack=self.pack, project_dir=self.projects)
        self.assertEqual(set(editor.photos), {"pose", "field", "battle"})
        editor.select_cell("field", 32, 0)
        self.assertEqual((editor.kind, editor.pose), ("field", 1))
        editor.layer.set("Front hair")
        editor.press(SimpleNamespace(x=EDITOR_SCALE*4, y=EDITOR_SCALE*2))
        editor.release()
        self.assertGreater(editor.project.composite("field", 1).getpixel((4, 2))[3], 0)
        self.assertEqual(editor.project.composite("field", 0).getpixel((4, 2))[3], 0)
        editor.select_cell("battle", 0, 48)
        self.assertEqual((editor.kind, editor.pose), ("battle", 7))
        editor.layer.set("Clothing")
        artwork = self.root / "clothes.png"
        Image.new("RGBA", (1, 1), "red").save(artwork)
        with patch("ffd.character_workshop.body_editor.filedialog.askopenfilename", return_value=str(artwork)):
            editor.choose_stamp()
        editor.press(SimpleNamespace(x=EDITOR_SCALE*4, y=EDITOR_SCALE*4))
        self.assertEqual(editor.project.composite("battle", 7).getpixel((4, 4)), (255, 0, 0, 255))
        editor.layer.set("Front accessories")
        sheet = self.root / "accessory.png"
        overlay = Image.new("RGBA", (112, 48))
        overlay.putpixel((7, 29), (20, 200, 80, 255))
        overlay.save(sheet)
        with patch("ffd.character_workshop.body_editor.filedialog.askopenfilename", return_value=str(sheet)):
            editor.import_sheet()
        self.assertEqual(editor.project.composite("battle", 7).getpixel((7, 5)), (20, 200, 80, 255))
        project_path = self.projects / "fixture.ffbody"
        exported = self.projects / "fixture.png"
        with patch("ffd.character_workshop.body_editor.filedialog.asksaveasfilename",
                   side_effect=(str(project_path), str(exported))):
            self.assertTrue(editor.save())
            editor.export()
        loaded, _ = load_project(project_path)
        self.assertEqual(loaded.composite("field", 1).getpixel((4, 2))[3], 255)
        with Image.open(exported) as image:
            self.assertEqual(image.getpixel((4, 28)), (255, 0, 0, 255))
            self.assertEqual(image.getpixel((7, 29)), (20, 200, 80, 255))
        editor.toggle_play()
        self.assertIsNotNone(editor.play_job)
        editor.destroy()
