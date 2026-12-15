"""M3 layer decomposition: role suggestions, reviewed labels, layer cutting (synthetic sheets)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ffd.recreation import layers

OUTLINE, SKIN, HAIR, ROBE, TRIM = 1, 2, 3, 4, 5
HAIR_OF = {0: (150, 70, 30), 1: (240, 220, 90)}


def sheet(key, robe_by_member, hair_shift=0):
    index = np.zeros((48, 112), np.uint8)
    index[30:46, 2:14] = ROBE
    index[1:6, 2:14] = HAIR
    index[6:12, 4:12] = SKIN
    index[12:14, 2:14] = TRIM
    index[0, :] = OUTLINE
    palettes = []
    for m in range(2):
        p = np.zeros((256, 3), np.int32)
        p[OUTLINE] = (16, 16, 24)
        p[SKIN] = (240, 190, 150)
        p[HAIR] = np.array(HAIR_OF[m]) + hair_shift
        p[ROBE] = robe_by_member[m]
        p[TRIM] = (200, 40, 40)
        palettes.append(p)
    return {"key": key, "kind": "battle", "entry": 30, "slot": "x", "slots": ["x"], "index": index,
            "palettes": palettes, "members": [0, 1], "slot_of": {0: 0, 1: 1}}


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.sheets = [sheet("battle:30:a", [(20, 90, 200), (90, 200, 20)]),
                       sheet("battle:32:b", [(200, 20, 90), (60, 60, 160)], hair_shift=6),
                       sheet("battle:34:c", [(30, 140, 140), (160, 30, 160)], hair_shift=-4)]

    def test_suggestions(self):
        sug = layers.suggest(self.sheets, head=1.1)            # recurrence only, no head-row rule
        roles = {k: r for k, (r, _) in sug["battle:30:a"].items()}
        self.assertEqual(roles, {OUTLINE: "outline", SKIN: "skin", HAIR: "hair", ROBE: "accent", TRIM: "outfit"})
        self.assertEqual(sug["battle:30:a"][OUTLINE][1], "HIGH")
        self.assertEqual(sug["battle:30:a"][HAIR][1], "LOW")

    def test_labels_override_and_queue(self):
        sug = layers.suggest(self.sheets)
        s = self.sheets[0]
        roles, queue = layers.resolve(s, sug, {})
        self.assertIn(HAIR, queue)
        self.assertNotIn(OUTLINE, queue)
        roles, queue = layers.resolve(s, sug, {s["key"]: {HAIR: "prop", SKIN: "skin", ROBE: "outfit"}})
        self.assertEqual(roles[HAIR], "prop")
        self.assertEqual(queue, [])

    def test_layer_images(self):
        sug = layers.suggest(self.sheets)
        roles, _ = layers.resolve(self.sheets[0], sug, {})
        out = layers.layer_images(self.sheets[0], 1, roles)
        ident = np.asarray(out["identity"])
        self.assertTrue((ident[3, 5] == (*HAIR_OF[1], 255)).all())
        self.assertEqual(ident[40, 5, 3], 0)
        body = np.asarray(out["body"])
        self.assertEqual(body[8, 6, 3], 255)
        self.assertEqual(int((np.asarray(out["outfit"])[..., 3] > 0).sum()), 16 * 12 + 2 * 12)

    def test_load_labels(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "layer_labels.json"
            p.write_text(json.dumps({"schema": layers.SCHEMA, "sheets": {"battle:30:a": {"roles": {"3": "hair", "4": "bogus"}, "reviewed": True}}}))
            self.assertEqual(layers.load_labels(p), {"battle:30:a": {3: "hair"}})
            p.write_text(json.dumps({"schema": "other"}))
            with self.assertRaises(ValueError):
                layers.load_labels(p)
            self.assertEqual(layers.load_labels(Path(d) / "missing.json"), {})

    def test_bindings(self):
        assets = [{"platform": "mobile", "member": "chpk.dat", "entry": 30, "palette": 2, "owners": ["boot job 2, chara_set member 2"]},
                  {"platform": "mobile", "member": "chpk.dat", "entry": 30, "palette": 3, "owners": ["boot job 2, chara_set member 2"]},
                  {"platform": "mobile", "member": "chpk.dat", "entry": 14, "palette": 0, "owners": ["chara_set member 1"]}]
        b = layers.bindings(assets)
        self.assertEqual(b, {"battle": {30: [2]}, "field": {14: 1}, "jobs": {30: 2}})


if __name__ == "__main__":
    unittest.main()
