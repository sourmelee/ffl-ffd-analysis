"""Shared layout rules preserve source art and explicit per-recipe decisions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from PIL import Image

from ffd.tilesets.geometry import shared_cells
from ffd.tilesets.reconstruction import fingerprint, render_layout
from ffd.ports.model import PortItem, PortSet, load_portset, save_portset
from ffd.sprites.mobile_tile_to_android import render_tileset_variant
from ffd.tilesets.provenance import TileProvenance
from ffd.tilesets.recipe_materials import cell
from ffd.tileset_genealogy.fingerprints import fingerprint as tile_fingerprint


class SharedGeometryTests(unittest.TestCase):
    def declaration(self, **extra):
        return {"target": [13, 0], "geometry_rules": [
            {"rule": "field-tall-grass-v1", "source": "native"}], "cells": {}, **extra}

    def test_explicit_correction_wins_and_unrelated_cells_are_not_changed(self):
        spec = self.declaration(cells={"66": [None, None], "12": ["native", 9]})
        cells, actions = shared_cells(spec, {"native": object()})
        self.assertEqual(cells["66"], [None, None])
        self.assertEqual(cells["83"], ["native", 54])
        self.assertEqual(cells["12"], ["native", 9])
        self.assertNotIn(66, actions)
        self.assertNotIn("53", cells)

    def test_unrelated_atlas_unknown_rule_and_missing_source_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "target family"):
            shared_cells(self.declaration(target=[5, 0]), {"native": object()})
        with self.assertRaisesRegex(ValueError, "Mobile donor"):
            shared_cells(self.declaration(), {})
        with self.assertRaisesRegex(ValueError, "Unknown"):
            shared_cells(self.declaration(geometry_rules=[{"rule": "unknown", "source": "native"}]), {})

    def test_rule_replays_for_distinct_palettes_without_borrowing_android_pixels(self):
        reference = Image.new("RGBA", (512, 512))
        for tile in [66, 83, 90]:
            x, y = tile % 16 * 32, tile // 16 * 32
            reference.paste((255, 0, 255, 255), (x, y, x + 32, y + 32))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            for variant, color in enumerate([(10, 90, 30, 255), (70, 35, 20, 255)]):
                source = Image.new("RGBA", (256, 256))
                for tile in [53, 54]:
                    x, y = tile % 16 * 16, tile // 16 * 16
                    source.paste(color, (x, y, x + 16, y + 16))
                spec = self.declaration(target=[13, variant], name="Fixture",
                    android_sha256=fingerprint(reference), sources={"native": {
                        "slot": "Fixture", "entry": 13, "palette": variant,
                        "sha256": fingerprint(source)}})
                path.write_text(json.dumps(spec))
                image, _notes, _donor = render_layout(path,
                    SimpleNamespace(tileset=lambda *_: source), reference, fill=False)
                for tile in [66, 83]:
                    self.assertEqual(image.getpixel((tile % 16 * 32, tile // 16 * 32)), color)
                self.assertEqual(image.getpixel((90 % 16 * 32, 90 // 16 * 32)), (0, 0, 0, 0))

    def test_portset_resolves_layout_relative_to_the_document(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.json"
            layout = path.with_name("layout.json")
            layout.write_text("{}")
            save_portset(PortSet(items=[PortItem("tileset", {"slot": "Fixture", "entry": 1},
                {"id": 7}, {"tileset_layout": "layout.json"})]), path)
            loaded = load_portset(path)
            self.assertEqual(Path(loaded.items[0].options["tileset_layout"]), layout.resolve())

    def test_portset_export_requires_an_explicit_hybrid_option_to_fill_gaps(self):
        from tools.tileset_conversion_audit import build_portset
        catalog = PortSet(items=[PortItem("tileset", {"slot": "Fixture", "entry": 1},
            {"id": value}, {"fill_from_android": True}) for value in (7, 8)])
        result = {"rows": [{"target": "mc7_0", "coverage": {"missing_mobile_cells": []}},
                           {"target": "mc8_0", "coverage": {"missing_mobile_cells": [66]}}]}
        strict = build_portset(result, catalog)
        self.assertEqual([item.target["id"] for item in strict.items], [7])
        self.assertFalse(strict.items[0].options["fill_from_android"])
        hybrid = build_portset(result, catalog, hybrid=True)
        self.assertEqual([item.target["id"] for item in hybrid.items], [7, 8])
        self.assertTrue(hybrid.items[1].options["fill_from_android"])

    def test_final_occupancy_uses_the_exact_variant_and_beats_a_saved_remap(self):
        source = Image.new("RGBA", (256, 256), "yellow")
        variant = Image.new("RGBA", (512, 512))
        variant.putpixel((33, 1), (0, 0, 0, 1))
        fallback = Image.new("RGBA", (512, 512), "red")
        trace = TileProvenance()
        output = render_tileset_variant(source, fallback, variant, mc_id=0, variant=2, fill=True,
            strategy="native", obb={}, spec={"cell_map": {"0,0": {"mobile_col": 1, "mobile_row": 0}}}, trace=trace)
        self.assertEqual(cell(output, 0, 32).getpixel((0, 0)), (0, 0, 0, 0))
        self.assertEqual(cell(output, 1, 32).getpixel((0, 0)), (255, 255, 0, 255))
        self.assertEqual(trace.describe(0, 0)["action"], "Transparent Android layout cell")
        self.assertEqual(trace.describe(0, 0)["contributors"], [])
        absent = render_tileset_variant(source, variant, None, mc_id=0, variant=3,
            fill=False, strategy="native", obb={})
        self.assertEqual(cell(absent, 0, 32).getpixel((0, 0)), (255, 255, 0, 255))

    def test_verified_relocation_retains_android_positions_after_variant_recolor(self):
        source = Image.new("RGBA", (256, 256), "green")
        source.paste("red", (11 * 16, 3 * 16, 11 * 16 + 8, 4 * 16))
        source.paste("yellow", (12 * 16, 3 * 16, 13 * 16, 3 * 16 + 8))
        original = Image.new("RGBA", (512, 512), "blue")
        original.paste("yellow", (12 * 32, 13 * 32, 13 * 32, 14 * 32))
        original.paste("red", (13 * 32, 13 * 32, 14 * 32, 14 * 32))
        rule = {"cells": {"220": 59, "221": 60}, "retain_android_cells": [59, 60],
                "automatic": {"targets": {"0_0": fingerprint(original)}, "source_topologies":
                              {str(t): [tile_fingerprint(cell(source, t))["topology"]] for t in (59, 60)}}}
        with patch("ffd.tilesets.geometry.geometry_rules", return_value={"fixture": rule}):
            output = render_tileset_variant(source, original, original, mc_id=0, variant=0,
                fill=False, strategy="native", obb={})
            recolored = render_tileset_variant(source, original, original, mc_id=0, variant=0,
                fill=False, strategy="nearest", obb={})
            different_target = render_tileset_variant(source, original, original, mc_id=1, variant=0,
                fill=False, strategy="native", obb={})
        for target, donor in ((220, 59), (221, 60)):
            expected = cell(source, donor).resize((32, 32), Image.Resampling.NEAREST)
            self.assertEqual(cell(output, target, 32).tobytes(), expected.tobytes())
            self.assertNotEqual(cell(different_target, target, 32).tobytes(), expected.tobytes())
        for target in (59, 60):
            self.assertEqual(cell(output, target, 32).tobytes(), cell(original, target, 32).tobytes())
            self.assertEqual(cell(recolored, target, 32).tobytes(), cell(original, target, 32).tobytes())

    def test_strict_portset_excludes_retained_android_art(self):
        from tools.tileset_conversion_audit import build_portset
        catalog = PortSet(items=[PortItem("tileset", {"slot": "Fixture", "entry": 0}, {"id": 0})])
        result = {"rows": [{"target": "mc0_0", "coverage": {
            "missing_mobile_cells": [], "retained_android_cells": [59, 60]}}]}
        self.assertFalse(build_portset(result, catalog).items)
        self.assertEqual(len(build_portset(result, catalog, hybrid=True).items), 1)


if __name__ == "__main__":
    unittest.main()
