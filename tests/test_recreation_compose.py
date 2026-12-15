"""M4 / G3: layer-group recolouring of Mobile party drawings (synthetic sheets)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from ffd.recreation import compose, layers
from tests.test_recreation_layers import HAIR, HAIR_OF, OUTLINE, ROBE, SKIN, TRIM, sheet

LABELS = {OUTLINE: "outline", SKIN: "skin", HAIR: "hair", ROBE: "accent", TRIM: "outfit"}


def field_sheet():
    s = sheet("field:13:f", [(20, 90, 200), (20, 90, 200)])
    s.update(kind="field", entry=13, members=[0], slot_of={0: 0}, palettes=s["palettes"][:1])
    return s


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.a = sheet("battle:30:a", [(20, 90, 200), (90, 200, 20)])
        self.b = sheet("battle:32:b", [(200, 20, 90), (60, 60, 160)], hair_shift=6)
        self.b["entry"] = 32
        self.f = field_sheet()
        sheets = [self.a, self.b, self.f]
        labels = {s["key"]: dict(LABELS) for s in sheets}
        self.ctx = compose.Context(sheets, labels=labels, ramps={"Ember": {"outfit": [(40, 8, 8), (200, 80, 40)]}},
                                   android=lambda stem: Image.new("RGBA", (4, 4), (250, 10, 10, 255)) if stem == "fldchr30_0" else None)

    def test_rank_map(self):
        self.assertEqual(compose.rank_map([(1, (0, 0, 0)), (2, (255, 255, 255))], [(9, 9, 9), (200, 200, 200)]),
                         {1: (9, 9, 9), 2: (200, 200, 200)})
        self.assertEqual(compose.rank_map([], [(1, 1, 1)]), {})

    def test_palette_swap_keeps_other_groups(self):
        pal, notes = compose.palette(self.ctx, self.a, 0, {"identity": {"member": 1}})
        self.assertEqual(tuple(pal[HAIR]), HAIR_OF[1])
        self.assertEqual(tuple(pal[ROBE]), (20, 90, 200))
        self.assertEqual(notes, [])

    def test_borrow_for_field_sheet(self):
        pal, notes = compose.palette(self.ctx, self.f, 0, {"identity": {"member": 1}})
        self.assertEqual(tuple(pal[HAIR]), HAIR_OF[1])               # member 1 battle hair (rank map, 1 colour)
        self.assertTrue(notes and "borrowed" in notes[0])
        pal, _ = compose.palette(self.ctx, self.a, 0, {"outfit": {"sheet": 32, "member": 0}})
        self.assertEqual(tuple(pal[ROBE]), (200, 20, 90))

    def test_ramps_android_and_base(self):
        pal, _ = compose.palette(self.ctx, self.a, 0, {"outfit": {"ramp": "Ember"}})
        self.assertEqual(tuple(pal[TRIM]), (200, 80, 40))             # a single index takes the ramp midpoint
        pal, _ = compose.palette(self.ctx, self.a, 1, {"outfit": {"colours": ["#102030"]}})
        self.assertEqual(tuple(pal[ROBE]), (16, 32, 48))
        pal, _ = compose.palette(self.ctx, self.a, 1, {"outfit": {"android": "fldchr30_0", "base": 0}})
        self.assertEqual(tuple(pal[ROBE]), (250, 10, 10))
        with self.assertRaises(ValueError):
            compose.palette(self.ctx, self.a, 0, {"outfit": {"android": "missing"}})
        with self.assertRaises(ValueError):
            compose.palette(self.ctx, self.a, 0, {"outfit": {"ramp": "Nope"}})
        with self.assertRaises(ValueError):
            compose.palette(self.ctx, self.a, 0, {"outfit": {"palette": 1, "bogus": 2}})
        with self.assertRaises(ValueError):
            compose.palette(self.ctx, self.a, 0, {"hat": {"palette": 1}})

    def test_render_is_identity_without_groups(self):
        image = np.asarray(compose.render(self.ctx, self.a, 1, {}))
        self.assertEqual(tuple(image[3, 5]), (*HAIR_OF[1], 255))
        self.assertEqual(image[20, 50, 3], 0)

    def test_load_ramps(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ramps.json"
            p.write_text(json.dumps({"schema": compose.RAMPS_SCHEMA, "ramps": {"Ice": {"hair": ["#ffffff", "#203040"]}}}))
            self.assertEqual(compose.load_ramps(p), {"Ice": {"hair": [(255, 255, 255), (32, 48, 64)]}})
            p.write_text(json.dumps({"schema": compose.RAMPS_SCHEMA, "ramps": {"Ice": {"cape": ["#ffffff"]}}}))
            with self.assertRaises(ValueError):
                compose.load_ramps(p)
            self.assertEqual(compose.load_ramps(Path(d) / "absent.json"), {})


if __name__ == "__main__":
    unittest.main()
