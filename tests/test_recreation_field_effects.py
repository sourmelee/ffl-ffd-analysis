"""Draft previews, including optional round trips with locally supplied archives."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from ffd.ports.android import AndroidBase, decode_container, decode_icp_engine
from ffd.ports.build import plan
from ffd.ports.convert import convert_item
from ffd.ports.model import load_portset, target_stem
from ffd.ports.sources import MobileSources
from ffd.recreation import field_effects as effects
from tools import ports

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / "data/drafts/field_effects.json"
OBB = ROOT.parent / "Android/main.obb"
SP = ROOT.parent / "Mobile/Scratchpads/Chapter1.sp"
# Pixel hashes of the isolated layout trials, independent of PNG compression.
EXPECTED = {
    "fldchr198_0": "28a07af091f9e0bb0766cec286e8f00cb7cfa372d8dc48b5160b1eb18bdaf11a",
    "fldchr198_1": "be324f2cd22648573f5ba0d9732c92bc55790cefc7020beb0dffc6ba2a65fd59",
    "fldchr198_2": "69c3af8002d859d2c842a658d8555d1f322473496f751da28d992e2b56c9ad3d",
    "fldchr193_0": "7d0fd7d6818274dbd622594dbd07834c204b5a3a349eebb62a1ffbab4bad1254",
}


class FieldDraftTests(unittest.TestCase):
    def setUp(self):
        self.ps = load_portset(DRAFTS)

    def test_isolated_and_disabled(self):
        self.assertEqual(self.ps.problems(), [])
        self.assertCountEqual(map(target_stem, self.ps.items), EXPECTED)
        self.assertFalse(any(item.enabled for item in self.ps.items))
        result = plan(self.ps, MobileSources({}), AndroidBase(), strict=True)
        self.assertFalse(result.raw or result.proper or result.errors)

    def test_preview_flags_are_temporary(self):
        before = DRAFTS.read_bytes()
        with tempfile.TemporaryDirectory() as out, patch.object(ports.B, "plan", return_value=ports.B.Plan()) as build:
            args = ["preview", str(DRAFTS), "--out", out]
            self.assertEqual(ports.main(args + ["--include-disabled"]), 0)
            self.assertTrue(all(i.enabled for i in build.call_args.args[0].items))
            self.assertEqual(ports.main(args), 0)
            self.assertFalse(any(i.enabled for i in build.call_args.args[0].items))
        self.assertEqual(DRAFTS.read_bytes(), before)

    def test_wrong_inputs_fail_closed(self):
        item = self.ps.items[0]
        stem = target_stem(item)
        sources = MobileSources({})
        with self.assertRaisesRegex(ValueError, "target"):
            effects.render_effect(item, sources, AndroidBase(), "fldchr154_0")
        base = AndroidBase(raw={stem + ".dat": b"changed", "field_anm.dat": b"other"})
        with self.assertRaisesRegex(ValueError, "Android original"):
            effects.render_effect(item, sources, base, stem)
        item.source["android_sha256"] = sha256(b"changed").hexdigest()
        with self.assertRaisesRegex(ValueError, "animation"):
            effects.render_effect(item, sources, base, stem)
        with patch.object(effects, "entry_image", return_value=Image.new("P", (32, 32))):
            with self.assertRaisesRegex(ValueError, "donor"):
                effects._donor(MobileSources({"S": {"chpk.dat": b"test"}}), "S",
                               self.ps.items[-1].source)

    def test_variant_edge_and_transparency(self):
        original = Image.new("RGBA", (128, 32), (1, 2, 3, 255))
        donor = Image.new("P", (32, 32), 1)
        result = effects._bubbles(donor, original, [["ff8000ff"]] * 3)
        self.assertEqual(result.getpixel((4, 4)), (255, 128, 0, 255))
        self.assertEqual(result.getpixel((94, 8)), (0, 0, 0, 0))
        self.assertEqual(result.crop((95, 0, 128, 32)).tobytes(),
                         original.crop((95, 0, 128, 32)).tobytes())
        self.assertEqual(original.getpixel((4, 4)), (1, 2, 3, 255))

    def test_smoke_bands_and_crystal_isolation(self):
        smoke = Image.new("P", (128, 96), 3)
        bands = effects._smoke(smoke)
        self.assertEqual(bands.shape, (57, 59))
        self.assertEqual(np.unique(bands).tolist(), [0, 2])
        self.assertEqual(bands[0, 0], 0)  # transparent border rounds the corners
        self.assertEqual(bands[28, 29], 2)
        result = effects._crystal(Image.new("P", (16, 24)), smoke, self.ps.items[-1].options["ramps"])
        self.assertEqual(result.getbbox(), (208, 4, 336, 118))

    @unittest.skipUnless(OBB.is_file() and SP.is_file(), "local main.obb and Chapter1.sp required")
    def test_retail_encoding_matches_trials(self):
        base = AndroidBase.from_obb(str(OBB))
        sources = MobileSources.from_paths({"Chapter 1": str(SP)})
        for item in self.ps.items:
            with self.subTest(item=item.id):
                result = convert_item(item, sources, base)
                decoded = decode_container(result.raw)
                self.assertEqual(decoded.tobytes(), result.image.tobytes())
                self.assertEqual(sha256(decoded.tobytes()).hexdigest(), EXPECTED[result.stem])
                self.assertEqual(result.logical, base.meta(result.stem)["logical"])
                self.assertEqual(result.container, base.meta(result.stem)["container"])
                if result.container == "ICP":
                    engine, logical, _ = decode_icp_engine(result.raw)
                    self.assertEqual(engine.tobytes(), decoded.tobytes())
                    self.assertEqual(logical, result.logical)
