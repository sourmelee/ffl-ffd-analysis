"""G4 derivation: 2:1 majority reduction, hard alpha, hue-preserving k-means, ramp fitting, converter hook."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ffd.recreation import derive, generate
from ffd.ports.model import PortItem
from ffd.ports.convert import convert_item


def sheet():
    a = np.zeros((8, 8, 4), np.uint8)
    a[0:2, 0:2] = (200, 0, 0, 255)          # red block
    a[0, 1] = (0, 0, 200, 255)              # minority pixel in the red block
    a[2:4, 2:4] = (0, 0, 0, 255)
    a[2, 2, 3] = a[2, 3, 3] = a[3, 2, 3] = 100   # mostly translucent block -> transparent
    a[4:8, 4:8] = (120, 40, 200, 255)       # small distinct purple area
    a[4:8, 0:4] = (230, 220, 200, 255)
    return Image.fromarray(a, "RGBA")


class DeriveTests(unittest.TestCase):
    def test_reduce_majority_and_hard_alpha(self):
        small = derive.reduce_2to1(sheet())
        self.assertEqual(tuple(small[0, 0]), (200, 0, 0, 255))
        self.assertEqual(small[1, 1, 3], 0)
        self.assertTrue(set(np.unique(small[..., 3])) <= {0, 255})

    def test_kmeans_keeps_rare_distinct_hue(self):
        px = np.array([(230, 220, 200)] * 900 + [(225, 215, 195)] * 80 + [(120, 40, 200)] * 20, np.uint8)
        self.assertIn((120, 40, 200), [tuple(c) for c in derive.kmeans(px, 2)])

    def test_derive_keeps_canvas_and_uses_ramp(self):
        image, ramp = derive.derive(sheet(), [(0, 0, 0), (255, 255, 255), (200, 0, 0), (100, 0, 220)])
        self.assertEqual(image.size, (8, 8))
        a = np.asarray(image)
        colours = {tuple(p[:3]) for p in a[a[..., 3] > 0]}
        self.assertTrue(colours <= {(0, 0, 0), (255, 255, 255), (200, 0, 0), (100, 0, 220)})
        self.assertEqual(tuple(a[0, 0]), tuple(a[1, 1]))          # integer 2x re-expansion

    def test_choose_ramp_threshold(self):
        ramps = [([(200, 0, 0), (120, 40, 200), (230, 220, 200), (0, 0, 0)], {"slot": "S", "pack": "ene.dat", "entry": 1, "palette": 0}),
                 ([(0, 255, 0), (0, 128, 0), (0, 64, 0), (0, 32, 0)], {"slot": "S", "pack": "ene.dat", "entry": 2, "palette": 0})]
        ref, err = generate.choose_ramp(sheet(), ramps, threshold=16)
        self.assertEqual(ref["entry"], 1)
        self.assertIsNone(generate.choose_ramp(sheet(), ramps[1:], threshold=5)[0])

    def test_converter_hook(self):
        base = SimpleNamespace(original_image=lambda stem: sheet(), meta=lambda stem: {"size": (8, 8)})
        item = PortItem(id="g4-mon1_0", enabled=False, kind="monster", source={"derive": "android", "stem": "mon1_0", "colours": 4},
                        target={"id": 1, "variant": 0, "mode": "replace"}, options={"logical": "original", "container": "auto", "filter": "auto"})
        out = convert_item(item, sources=None, base=base, encode_files=False)
        self.assertEqual(out.image.size, (8, 8))
        self.assertIn("derived from Android art", out.notes[0])


if __name__ == "__main__":
    unittest.main()
