"""Retail reference wardrobe: library validation, Creator compositing and the save/export guard."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ffd.character_workshop import retail_wardrobe as R
from ffd.character_workshop.body_project import CELL, BodyProject
from ffd.character_workshop.creator_bodies import starter_templates
from ffd.character_workshop.creator_model import Character, character_bytes, export_sheet, lookup_item


def _cell(color):
    image = Image.new("RGBA", CELL)
    for y in range(4, 12):
        for x in range(5, 10):
            image.putpixel((x, y), color)
    out = io.BytesIO(); image.save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


def library(**changes):
    doc = {"schema": R.SCHEMA, "namespace": R.NAMESPACE, "source": R.SOURCE, "items": [
        {"key": "retail:outfit:1:0", "role": "outfit", "owner": 1, "cut": 0, "name": "Test outfit", "outfit": "Retail · Test",
         "status": "pending", "variants": [
             {"name": "A", "source": {"scratchpad": "Chapter1", "entry": 30, "palette": 0}, "cells": {"battle": {"0": _cell((200, 0, 0, 255)), "7": _cell((0, 0, 200, 255))}}},
             {"name": "B", "source": {"scratchpad": "Chapter3", "entry": 30, "palette": 1}, "cells": {"battle": {"0": _cell((0, 200, 0, 255))}}}]}]}
    doc.update(changes)
    return doc


class RetailWardrobeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "retail.json"
        self.path.write_text(json.dumps(library()), encoding="utf-8")
        self._default = R.DEFAULT_PATH
        R.DEFAULT_PATH = self.path
        R._CACHE.clear()

    def tearDown(self):
        R.DEFAULT_PATH = self._default
        R._CACHE.clear()
        self.tmp.cleanup()

    def test_library_validation(self):
        items = R.load()
        self.assertEqual([item.key for item in items], ["retail:outfit:1:0"])
        self.assertEqual(items[0].variants, ("A", "B"))
        self.assertEqual(items[0].category, "Retail outfit")
        for bad in (library(schema="x"), library(namespace="custom"),
                    library(items=[dict(library()["items"][0], key="outfit:1")]),
                    library(items=[dict(library()["items"][0], role="weapon")])):
            with self.assertRaises(R.RetailWardrobeError):
                R.parse(bad)
        cells = library()["items"][0]
        cells["variants"][0]["cells"]["battle"]["14"] = cells["variants"][0]["cells"]["battle"]["0"]
        with self.assertRaises(R.RetailWardrobeError):
            R.parse(library(items=[cells]))

    def test_missing_library_is_empty(self):
        R.DEFAULT_PATH = Path(self.tmp.name) / "absent.json"
        self.assertEqual(R.load(), ())
        self.assertIsNone(R.lookup("retail:outfit:1:0"))

    def test_creator_composites_battle_cells_and_refuses_save_and_export(self):
        character = Character(BodyProject("standard", starter_templates()["standard"]))
        character.equip("retail:outfit:1:0")
        self.assertIs(lookup_item("retail:outfit:1:0"), R.load()[0])
        atlas, missing = character.item_art("battle", character.equipped[0])
        self.assertEqual(atlas.getpixel((7, 6)), (200, 0, 0, 255))
        self.assertEqual(atlas.getpixel((7, 24 + 6)), (0, 0, 200, 255))
        self.assertIn(1, missing)
        self.assertEqual(len(character.item_art("field", character.equipped[0])[1]),
                         len(character.body.sheets["field"].poses))
        character.equip("retail:outfit:1:0", "B")
        self.assertEqual(character.item_art("battle", character.equipped[0])[0].getpixel((7, 6)), (0, 200, 0, 255))
        with self.assertRaises(R.RetailWardrobeError):
            character_bytes(character)
        target = Path(self.tmp.name) / "sheet.png"
        with self.assertRaises(R.RetailWardrobeError):
            export_sheet(character, "battle", target)
        self.assertFalse(target.exists())
        character.remove("retail:outfit:1:0")
        self.assertTrue(character_bytes(character))


if __name__ == "__main__":
    unittest.main()
