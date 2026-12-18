"""Verify the bundled custom wardrobe, portable characters and live creator."""
from collections import Counter
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageTk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ffd.character_workshop.body_project import CELL, KINDS, BodyProject, save_project
from ffd.character_workshop.creator_bodies import starter_templates
from ffd.character_workshop.creator_model import (
    Character, Equipped, export_sheet, open_character, save_character,
)
from ffd.character_workshop.starter_wardrobe import INVENTORY, ITEMS, PRESETS, SOURCE, search


class CreatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = starter_templates()

    def new(self, body="standard"):
        return Character(BodyProject(body, self.templates[body]))

    def test_bundled_item_names_palettes_and_presets(self):
        self.assertEqual(len(INVENTORY), 27)
        self.assertEqual(len(ITEMS), len({item.name for item in ITEMS}))
        self.assertEqual([item.key for item in search("Tops", "harbor lagoon")], ["courier-jacket"])
        self.assertEqual(len(search("Hair")), 5)
        self.assertTrue(all(item.outfit == "Garden Warden" for item in search(outfit="Garden Warden")))
        character = self.new()
        for name, keys in PRESETS.items():
            character.preset(name)
            self.assertEqual(set(keys), {part.key for part in character.equipped})
            slots = [slot for part in character.equipped for slot in part.item.slots]
            self.assertEqual(len(slots), len(set(slots)))

    def test_equip_replace_conflicting_slots_and_recolor(self):
        c = self.new()
        blank = c.composite("field").tobytes()
        c.equip("scout-windcut")
        c.equip("courier-jacket")
        c.equip("scout-breeches")
        c.equip("keeper-robe")
        self.assertEqual({p.key for p in c.equipped}, {"scout-windcut", "keeper-robe"})
        first = c.composite("field").tobytes()
        self.assertNotEqual(first, blank)
        c.equip("keeper-robe", "Lagoon")
        self.assertNotEqual(first, c.composite("field").tobytes())
        c.equip("scout-breeches")
        self.assertEqual({p.key for p in c.equipped}, {"scout-windcut", "scout-breeches"})
        c.undo()
        self.assertIn(Equipped("keeper-robe", "Lagoon"), c.equipped)
        c.redo()
        self.assertIn(Equipped("scout-breeches", "Sand"), c.equipped)
        c.remove("scout-breeches")
        c.remove("scout-windcut")
        self.assertEqual(c.composite("field").tobytes(), blank)
        c.set_skin("Umber")
        self.assertNotEqual(c.composite("field").tobytes(), blank)
        self.assertEqual(c.composite("field").getpixel((0, 0))[3], 0)

    def test_body_and_pose_support(self):
        self.assertEqual(set(self.templates), {"standard", "slim", "broad", "tall", "compact"})
        for body in self.templates:
            c = self.new(body)
            for kind, ground, pos in (("field", 29, 5), ("battle", 6, 6)):
                sheet = c.body.sheets[kind]
                self.assertEqual(sheet.poses[ground].motion, "ground")
                coverage = Counter(c.item_art(kind, Equipped(item.key, item.variants[0]))[1]
                                   for item in ITEMS)
                self.assertEqual(coverage, {(): 11, (ground,): 16})
                first = c.pose_art(kind, Equipped("scout-windcut", "Copper"), 0)
                other = c.pose_art(kind, Equipped("scout-windcut", "Copper"), pos)
                self.assertTrue(first.tobytes() != other.tobytes())
        c = self.new()
        c.equip("scout-windcut")
        c.set_offset("scout-windcut", -8, 0)
        part = c.equipped[0]
        art, missing = c.item_art("field", part)
        self.assertIn(0, missing)
        self.assertIsNone(art.crop(c.body.sheets["field"].poses[0].rect).getbbox())
        c.set_body(self.new("broad").body)
        self.assertEqual(c.body.body_type, "broad")
        self.assertEqual(c.equipped, (part,))
        c.undo()
        self.assertEqual(c.body.body_type, "standard")

    def test_body_project_compatibility_and_editable_round_trip(self):
        character = self.new()
        color = (220, 40, 100, 255)
        art = Image.new("RGBA", (1, 1), color)
        character.body.place_artwork("field", 0, "Front hair", art, 4, 4)
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory)
            body_path = local / "existing.ffbody"
            save_project(character.body, body_path)
            original = body_path.read_bytes()
            c, previous = open_character(body_path)
            self.assertIsNone(previous)
            c.rename("Ember")
            c.preset("Trail Scout")
            c.equip("courier-jacket", "Ocean")
            c.equip("keeper-sandals")
            c.rename_item("courier-jacket", "Mariner's Jacket")
            c.set_skin("Amber")
            part = next(p for p in c.equipped if p.key == "courier-jacket")
            self.assertIn("Mariner's Jacket", c.missing("battle", 6))
            correction = Image.new("RGBA", CELL, (0, 0, 0, 0))
            correction.putpixel((7, 17), color)
            c.override_pose("battle", part, 6, correction)
            self.assertNotIn("Mariner's Jacket", c.missing("battle", 6))
            self.assertEqual(c.composite("field", 0).getpixel((4, 4)), color)
            path = local / "ember.ffchar"
            checksum = save_character(c, path)
            with ZipFile(path) as archive:
                data = json.loads(archive.read("character.json"))
                self.assertEqual((data["namespace"], data["source"]), ("custom", SOURCE))
                self.assertEqual(len(data["items"]), len(c.equipped))
            loaded, saved = open_character(path)
            self.assertEqual(checksum, saved)
            self.assertEqual((loaded.name, loaded.equipped, loaded.names), (c.name, c.equipped, c.names))
            self.assertFalse(loaded.dirty)
            self.assertEqual(body_path.read_bytes(), original)
            self.assertEqual(loaded.pose_art("battle", part, 6).getpixel((7, 17)), color)
            for kind in KINDS:
                first, second = local / f"{kind}.png", local / f"reopened-{kind}.png"
                export_sheet(c, kind, first)
                export_sheet(loaded, kind, second)
                self.assertEqual(first.read_bytes(), second.read_bytes())
                with self.assertRaises(FileExistsError):
                    export_sheet(loaded, kind, second)
            loaded.override_pose("battle", part, 6, None)
            self.assertIn("Mariner's Jacket", loaded.missing("battle", 6))
            loaded.undo()
            self.assertNotIn("Mariner's Jacket", loaded.missing("battle", 6))
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed on disk"):
                save_character(loaded, path, previous_hash=checksum)

    @patch("ffd.character_workshop.retail_wardrobe.load", new=lambda path=None: ())
    def test_live_inventory_and_pose_preview(self):
        import tkinter as tk

        from ffd.character_workshop.creator_view import CreatorView

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gui.ffchar"
            png = path.with_suffix(".png")
            with (patch("ffd.character_workshop.creator_view.load_config", return_value={}),
                  patch("ffd.character_workshop.creator_view.DEFAULT_TEMPLATES", path.parent)):
                view = CreatorView(root, output_dir=path.parent)
            root.update()
            self.assertEqual(len(view.inventory.get_children()), 27)
            blank = ImageTk.getimage(view.photo).tobytes()
            view.inventory.selection_set("scout-windcut")
            root.update()
            self.assertEqual(view.character.equipped[0].key, "scout-windcut")
            self.assertTrue(ImageTk.getimage(view.photo).tobytes() != blank)
            view.inventory.selection_set("courier-crop")
            root.update()
            self.assertEqual([part.key for part in view.character.equipped], ["courier-crop"])
            view.variant.set("Copper")
            view.variant.event_generate("<<ComboboxSelected>>")
            root.update()
            self.assertEqual(view.character.equipped[0].variant, "Copper")
            with (patch("ffd.character_workshop.creator_view.load_config", return_value={}),
                  patch("ffd.character_workshop.creator_view.save_config") as save_settings):
                view.toggle_favorite()
                save_settings.assert_called_once_with({"creator_favorites": ["courier-crop"]})
            view.collection.set("Favorites")
            view.refresh_inventory()
            self.assertEqual(view.inventory.get_children(), ("courier-crop",))
            view.collection.set("Recent")
            view.refresh_inventory()
            self.assertEqual(view.inventory.get_children(), ("courier-crop", "scout-windcut"))
            view.collection.set("All items")
            view.query.set("harbor jacket")
            self.assertEqual(view.inventory.get_children(), ("courier-jacket",))
            view.kind_var.set("battle")
            view.change_kind()
            view.pose_box.current(3)
            view.pose_box.event_generate("<<ComboboxSelected>>")
            view.show_sheet.set(True)
            root.update()
            self.assertEqual((view.kind, view.pose), ("battle", 3))
            view.edit_pose()
            dialog = next(window for window in view.winfo_children() if isinstance(window, tk.Toplevel))
            dialog.draw(SimpleNamespace(x=1, y=1))
            dialog.finish(dialog.artwork)
            self.assertEqual(view.character.pose_art("battle", view.character.equipped[0], 3).getpixel((0, 0)),
                             (74, 38, 55, 255))
            view.toggle_sheet()
            self.assertEqual(view.photo.width(), 336)
            with patch("ffd.character_workshop.creator_view.filedialog.asksaveasfilename", return_value=path):
                view.save()
            self.assertFalse(view.character.dirty)
            with patch("ffd.character_workshop.creator_view.filedialog.askopenfilename", return_value=path):
                view.open()
            self.assertEqual(view.character.equipped[0], Equipped("courier-crop", "Copper"))
            with patch("ffd.character_workshop.creator_view.filedialog.asksaveasfilename", return_value=png):
                view.export()
            with Image.open(png) as result:
                self.assertEqual(result.size, (112, 48))


if __name__ == "__main__":
    unittest.main()
