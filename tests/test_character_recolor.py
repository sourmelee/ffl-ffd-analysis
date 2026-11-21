"""Index identity and deployable character recolors, including real local assets."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from ffd.images.ic import parse_ic, render_ic
from ffd.mobile.images import entry_image
from ffd.ports.character_recolor import (apply_mapping, palette_rows, suggest_mapping,
                                         indexed_sheet, sheet_fingerprint, recolor_source)
from ffd.ports.model import PortItem, PortSet
from ffd.ports.sources import MobileSources


def duplicate_ic():
    # Indices 1/2 share RGB; converting RGBA back to P would collapse them.
    header = b"ic\x00\x08\x00\x08\x03" + bytes([0, 0, 0, 10, 20, 30, 10, 20, 30]) + b"\xff"
    return header + bytes([0x01, 0x22, 0x11, 0x20])*8


def pack_ic(ic):
    blob = (8).to_bytes(4, "big") + (8+len(ic)).to_bytes(4, "big") + ic
    return (8).to_bytes(4, "big") + (8+len(blob)).to_bytes(4, "big") + blob


class PaletteTests(unittest.TestCase):
    def setUp(self):
        self.im = render_ic(parse_ic(duplicate_ic()), indexed=True)

    def test_original_indices_survive_duplicate_colors(self):
        self.assertEqual(self.im.tobytes()[:8], bytes([0, 1, 2, 2, 1, 1, 2, 0]))
        im = entry_image(pack_ic(duplicate_ic()), 0, indexed=True)
        self.assertEqual(im.tobytes(), self.im.tobytes())
        self.assertEqual(im.convert("RGBA").tobytes(), render_ic(parse_ic(duplicate_ic())).tobytes())

    def test_independent_recolor_preserves_geometry_and_alpha(self):
        out = apply_mapping(self.im, {"2": [0, 200, 5]})
        self.assertEqual(out.tobytes(), self.im.tobytes())
        self.assertEqual(out.convert("RGBA").getpixel((1, 0)), (30, 20, 10, 255))
        self.assertEqual(out.convert("RGBA").getpixel((2, 0)), (0, 200, 5, 255))
        self.assertEqual(out.convert("RGBA").getchannel("A").tobytes(), self.im.convert("RGBA").getchannel("A").tobytes())
        self.assertEqual(self.im.getpalette()[6:9], [30, 20, 10])

    def test_transparency_invalid_colors_and_versions_are_rejected(self):
        for mapping in ({"0": [1, 2, 3]}, {"3": [1, 2, 3]}, {"1": [256, 2, 3]}, {"1": [True, 2, 3]}):
            with self.assertRaises(ValueError):
                apply_mapping(self.im, mapping)

    def test_suggestions_use_existing_donor_colors(self):
        donor = apply_mapping(self.im, {"1": [1, 2, 3], "2": [50, 60, 70]})
        for strategy in ("index", "luminance"):
            colors = suggest_mapping(self.im, donor, strategy)
            self.assertEqual(set(map(tuple, colors.values())), {(1, 2, 3), (50, 60, 70)})
            self.assertEqual(apply_mapping(self.im, colors).tobytes(), self.im.tobytes())

    def test_source_palette_out_of_range_fails_instead_of_base_fallback(self):
        src = MobileSources({"test": {"chpk.dat": pack_ic(duplicate_ic())}})
        with self.assertRaises(ValueError):
            indexed_sheet(src, {"slot": "test", "entry": 0, "palette": 1})

    def test_recipe_json_roundtrip(self):
        item = PortItem("character", {"slot": "test", "entry": 0}, {"stem": "fldchr13_0"},
                        {"recolor": {"version": 1, "colors": {"2": [4, 5, 6]}}})
        restored = PortSet.from_json(json.loads(json.dumps(PortSet(items=[item]).to_json())))
        self.assertEqual(restored.items[0].options, item.options)

    def test_recipe_rejects_changed_source(self):
        src = MobileSources({"test": {"chpk.dat": pack_ic(duplicate_ic())}})
        source = {"slot": "test", "entry": 0}
        recipe = {"version": 1, "source_sha256": sheet_fingerprint(self.im), "colors": {}}
        self.assertEqual(recolor_source(src, source, recipe).tobytes(), self.im.convert("RGBA").tobytes())
        recipe["source_sha256"] = "different"
        with self.assertRaises(ValueError):
            recolor_source(src, source, recipe)

    def test_port_builder_keeps_character_recipe(self):
        from types import SimpleNamespace
        from ffd.ports.tab import PortBuilderTab
        var = lambda value: SimpleNamespace(get=lambda: value)
        recipe = {"version": 1, "colors": {"2": [4, 5, 6]}}
        item = PortItem("character", {"slot": "test", "entry": 0}, {"id": 13}, {"recolor": recipe})
        values = {"mode": "replace", "variant": "0", "id": "13", "stem": "", "spec": "auto",
                  "menu_sheet": True, "container": "auto", "filter": "auto", "logical": "original", "note": ""}
        fake = SimpleNamespace(draft=item, v={k: var(v) for k,v in values.items()})
        out = PortBuilderTab._collect(fake)
        self.assertEqual(out.options["recolor"], recipe)
        out.options["recolor"]["colors"]["2"][0] = 99
        self.assertEqual(recipe["colors"]["2"], [4, 5, 6])


ROOT = Path(__file__).resolve().parents[2]
SP = ROOT / "Mobile/Scratchpads/ChapterGladiatorHall.sp"
RAW = ROOT / "Android/raw_obb"


@unittest.skipUnless(SP.is_file() and RAW.is_dir(), "Local game data required")
class RetailConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.containers import parse_sp
        from ffd.ports.android import AndroidBase
        cls.sources = MobileSources({"Postgame": parse_sp(SP)})
        cls.base = AndroidBase.from_folders(raw_dir=RAW)

    def test_field_and_battle_encoded_overlays_match_engine_decoder(self):
        from ffd.ports.build import plan, write_ffseraph
        from ffd.ports.convert import convert_item
        from ffd.ports.android import decode_icp_engine
        for entry, target in ((13, "fldchr13_0"), (30, "fldchr30_4")):
            with self.subTest(target=target):
                source = {"slot": "Postgame", "pack": "chpk.dat", "entry": entry, "palette": 0}
                im = indexed_sheet(self.sources, source)
                donor = indexed_sheet(self.sources, dict(source, entry=17) if entry == 13 else dict(source, palette=4))
                colors = suggest_mapping(im, donor)
                item = PortItem("character", source, {"stem": target, "mode": "replace"},
                                {"recolor": {"version": 1, "colors": colors}})
                preview = convert_item(item, self.sources, self.base, encode_files=False)
                p = plan(PortSet(items=[item]), self.sources, self.base, strict=True)
                self.assertFalse(p.errors)
                self.assertEqual(preview.image.tobytes(), p.converted[0].image.tobytes())
                for converted in p.converted:
                    im_back, logical, _ = decode_icp_engine(converted.raw)
                    self.assertEqual(im_back.tobytes(), converted.image.tobytes())
                    self.assertEqual(tuple(logical), converted.logical)
                if entry == 30:
                    self.assertIn(target + "_1.dat", p.raw)
                    self.assertIn(target + "_1.png", p.proper)
                with tempfile.TemporaryDirectory() as tmp:
                    written = write_ffseraph(p, tmp)
                    for n in written["written"]:
                        self.assertEqual((Path(tmp)/n).read_bytes(), p.proper.get(n, p.raw.get(n)))
                self.assertEqual(apply_mapping(im, colors).tobytes(), im.tobytes())


if __name__ == "__main__":
    unittest.main()
