"""Actual converter provenance, source identity and linked inspector behavior."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.tilesets.provenance import TileProvenance
from ffd.sprites.mobile_tile_to_android import convert_mobile_tileset_to_android, render_tileset_variant
from ffd.maps.cell_inspection import android_cell, mobile_cell
from ffd.maps.linking import CounterpartIndex, PairChoices
from tests.test_map_linking import record, pair
from tests import test_map_linking as map_fixtures
from tests import test_tileset_matching as tile_fixtures
from tests.test_tileset_genealogy_map_sources import mobile_source


def spec():
    return {"mobile_source": {"chapter": "A", "cpk_entry": 1, "palette": 0},
        "android_target": {"mc_id": 5, "variant": 0, "output_size": [64, 32], "fill_from_android": False}}


class ConverterTraceTests(unittest.TestCase):
    def setUp(self):
        self.source = Image.new("RGBA", (32, 16), (200, 30, 40, 255))
        self.android = Image.new("RGBA", (64, 32), (10, 20, 220, 255))

    def render(self, recipe=None, provider=None):
        recipe = recipe or spec()
        before = deepcopy(recipe)
        untraced = convert_mobile_tileset_to_android(self.source, recipe, self.android, provider)
        trace = TileProvenance()
        traced = convert_mobile_tileset_to_android(self.source, recipe, self.android, provider, trace=trace)
        self.assertEqual(untraced.tobytes(), traced.tobytes())
        self.assertEqual(before, recipe)
        return trace

    def test_identity_trace_retains_source_and_does_not_change_pixels(self):
        trace = self.render()
        cell = trace.describe(1, 0)
        self.assertEqual(cell["contributors"][0]["source"]["chapter"], "A")
        self.assertEqual(cell["contributors"][0]["cell"], (1, 0))
        self.assertEqual(trace.crop(cell["contributors"][0]).getpixel((0, 0)), (200, 30, 40, 255))

    def test_primary_remap_and_flip_report_actual_coordinates(self):
        self.source.putpixel((16, 0), (0, 200, 0, 255))
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 1, "mobile_row": 0, "flip_h": True}}
        cell = self.render(recipe).describe(0, 0)
        step = cell["contributors"][0]
        self.assertEqual(step["cell"], (1, 0))
        self.assertTrue(step["flip_h"])
        self.assertEqual(cell["image"].getpixel((30, 0)), (0, 200, 0, 255))

    def test_remote_remap_is_reported_as_remote_not_primary(self):
        donor = Image.new("RGBA", (16, 16), (0, 200, 0, 255))
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 0, "mobile_row": 0,
            "src_chapter": "B", "src_cpk": 9, "src_palette": 1}}
        cell = self.render(recipe, lambda *_: donor).describe(0, 0)
        self.assertEqual(cell["contributors"][0]["source"]["chapter"], "B")
        self.assertEqual(cell["contributors"][0]["source"]["cpk_entry"], 9)

    def test_missing_remote_source_discloses_the_primary_fallback(self):
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 1, "mobile_row": 0, "src_cpk": 9, "src_chapter": "missing"}}
        cell = self.render(recipe, lambda *_: None).describe(0, 0)
        self.assertEqual(cell["contributors"][0]["source"]["chapter"], "A")
        self.assertIn("Secondary donor unavailable", cell["warnings"][0])

    def test_partial_alpha_remap_retains_both_mobile_contributors(self):
        donor = Image.new("RGBA", (16, 16), (0, 200, 0, 128))
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 0, "mobile_row": 0, "src_cpk": 9, "src_chapter": "B"}}
        cell = self.render(recipe, lambda *_: donor).describe(0, 0)
        self.assertEqual([s["source"]["chapter"] for s in cell["contributors"]], ["A", "B"])
        self.assertEqual(cell["action"], "Alpha-masked Mobile remap")

    def test_transparent_remap_does_not_falsely_replace_the_underlying_source(self):
        donor = Image.new("RGBA", (16, 16))
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 0, "mobile_row": 0, "src_cpk": 9, "src_chapter": "B"}}
        cell = self.render(recipe, lambda *_: donor).describe(0, 0)
        self.assertEqual([s["source"]["chapter"] for s in cell["contributors"]], ["A"])
        self.assertTrue(any("Transparent remap" in w for w in cell["warnings"]))

    def test_force_android_supersedes_mobile_remap(self):
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 1, "mobile_row": 0}}
        recipe["android_target"]["force_android_cells"] = ["0,0"]
        cell = self.render(recipe).describe(0, 0)
        self.assertEqual(cell["action"], "Forced Android cell")
        self.assertEqual([s["source"]["platform"] for s in cell["contributors"]], ["android"])
        self.assertEqual([s["action"] for s in cell["history"]], ["Mobile identity cell", "Mobile cell remap", "Forced Android cell"])

    def test_backfill_is_android_material_not_mobile_recovery(self):
        self.source.paste((0, 0, 0, 0), (16, 0, 32, 16))
        recipe = spec()
        recipe["android_target"]["fill_from_android"] = True
        cell = self.render(recipe).describe(1, 0)
        self.assertEqual(cell["action"], "Android backfill")
        self.assertEqual(cell["contributors"][0]["source"]["platform"], "android")

    def test_transparency_alone_is_not_classified_as_missing(self):
        self.source.paste((0, 0, 0, 0), (16, 0, 32, 16))
        cell = self.render().describe(1, 0)
        self.assertTrue(cell["transparent"])
        self.assertEqual(cell["action"], "Mobile identity cell")
        self.assertFalse(cell["contributors"])

    def test_invalid_remap_retains_primary_with_warning(self):
        recipe = spec()
        recipe["cell_map"] = {"0,0": {"mobile_col": 90, "mobile_row": 0}}
        cell = self.render(recipe).describe(0, 0)
        self.assertEqual(cell["action"], "Mobile identity cell")
        self.assertIn("outside the donor grid", cell["warnings"][0])

    def test_verbatim_has_no_fabricated_mobile_contributor(self):
        trace = TileProvenance()
        out = render_tileset_variant(self.source, self.android, self.android,
            mc_id=5, variant=2, fill=False, strategy="verbatim", obb={}, trace=trace)
        self.assertEqual(out.tobytes(), self.android.tobytes())
        self.assertEqual(trace.describe(0, 0)["contributors"][0]["source"]["platform"], "android")


class InspectorModelTests(unittest.TestCase):
    def test_mobile_cell_uses_the_native_plane_and_palette(self):
        files = mobile_source()
        raw = bytearray(files["mpk0.dat"])
        raw[5] = 1
        files["mpk0.dat"] = bytes(raw)
        r = record()
        r.slot = "A"
        r.parsed["_raw_chunk"] = files["mpk0.dat"]
        data = SimpleNamespace(sp_slots={"A": files}, sp_paths={})
        with patch("ffd.tilesets.parser.MobileTilesetResolver", tile_fixtures.Resolver):
            cell = mobile_cell(r, 1, 0, 1, data)
        self.assertEqual((cell["tile"], cell["slot"]), (1, 0))
        self.assertEqual(cell["sources"][0]["step"]["cell"], (1, 0))

    def test_navigation_choice_does_not_align_coordinates(self):
        m, a = record(), record("android")
        choices = PairChoices()
        choices.remember(m, a)
        index = CounterpartIndex({m.key: m, a.key: a}, choices=choices)
        self.assertIsNone(index.aligned_layer(m.key, a.key, 0))

    def test_independent_alignment_is_limited_to_its_reviewed_layer_and_hashes(self):
        m, a = record(), record("android")
        index = CounterpartIndex({m.key: m, a.key: a}, reviewed=[pair(m, a,
            independent_of_tile_matching=True, layers=[[1, 0]])])
        self.assertEqual(index.aligned_layer(m.key, a.key, 1), 0)
        self.assertEqual(index.aligned_layer(a.key, m.key, 0), 1)
        self.assertIsNone(index.aligned_layer(m.key, a.key, 0))
        a.raw_hash = "changed"
        self.assertIsNone(index.aligned_layer(m.key, a.key, 1))

    def test_different_map_dimensions_do_not_imply_an_identity_coordinate_grid(self):
        m, a = record(), record("android")
        a.parsed["w"] = 3
        index = CounterpartIndex({m.key: m, a.key: a}, reviewed=[pair(m, a,
            independent_of_tile_matching=True, layers=[[0, 0]])])
        self.assertIsNone(index.aligned_layer(m.key, a.key, 0))


class ProviderInspectionTests(unittest.TestCase):
    """Use the existing synthetic source setup; add trace-specific integration."""
    setUp = tile_fixtures.ConsumerTests.setUp
    def test_provider_trace_matches_pixel_crop_and_native_source_identity(self):
        from ffd.tilesets.substitution import mobile_tileset_provider
        provider = mobile_tileset_provider(self.data, with_provenance=True)
        sheet = provider(5, 2)
        trace = provider.provenance[(5, 2)]
        self.assertEqual(trace.describe(0, 0)["image"].tobytes(), sheet.crop((0, 0, 32, 32)).tobytes())
        self.assertEqual(trace.describe(0, 0)["contributors"][0]["source"]["chapter"], "Actual")

    def test_inspector_uses_captured_slot_resolution_and_view_override(self):
        from ffd.tilesets.substitution import mobile_tileset_provider
        provider = mobile_tileset_provider(self.data, with_provenance=True)
        r = record("android")
        context = {"map_key": r.key, "parsed": r.parsed, "resolve_cell": lambda *_: (99, 1),
                   "overrides": {(99, 1): (5, 2)}, "tile_size": 32}
        result = android_cell(r, context, 0, 0, 0, provider, self.obb)
        self.assertEqual(result["target"], (5, 2))
        self.assertTrue(any("View override" in line for line in result["lines"]))

    def test_clear_cell_draws_no_tile_and_does_not_invent_a_supplier(self):
        r = record("android")
        r.parsed["layers"] = [[(0, 0, 0)] * 4]
        context = {"map_key": r.key, "parsed": r.parsed, "resolve_cell": lambda *_: self.fail("Clear cell must not resolve a sheet")}
        result = android_cell(r, context, 0, 0, 0, lambda *_: self.fail("not drawn"), self.obb)
        self.assertFalse(result["sources"])
        self.assertIn("Clear tile word", result["lines"][-1])

    def test_hidden_layer_does_not_shift_other_layer_numbers(self):
        from ffd.tilesets.substitution import mobile_tileset_provider
        provider = mobile_tileset_provider(self.data, with_provenance=True)
        r = record("android")
        r.parsed["layers"] = [[(0, 0, 1)] * 4, [(0, 0, 1)] * 4]
        shown = {**r.parsed, "layers": [[], r.parsed["layers"][1]]}
        context = {"map_key": r.key, "parsed": shown, "raw_parsed": r.parsed,
                   "resolve_cell": lambda *_: (5, 2), "tile_size": 32}
        result = android_cell(r, context, 0, 0, 0, provider, self.obb)
        self.assertFalse(result["visible"])
        self.assertEqual(result["layer"], 0)
        self.assertTrue(any("Layer is hidden" in s for s in result["lines"]))

    def test_stale_render_context_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Displayed map changed"):
            android_cell(record("android"), {"map_key": "other"}, 0, 0, 0, None, self.obb)

    def test_android_original_variant_fallback_is_explicit(self):
        from ffd.tilesets.substitution import mobile_tileset_provider
        provider = mobile_tileset_provider(self.data, with_provenance=True)
        r = record("android")
        context = {"map_key": r.key, "parsed": r.parsed,
                   "resolve_cell": lambda *_: (5, 3), "tile_size": 32}
        result = android_cell(r, context, 0, 0, 0, provider, self.obb)
        self.assertIsNotNone(result["images"]["android"])
        self.assertTrue(any("falls back" in s for s in result["lines"]))

    def test_rendered_recipe_snapshot_is_not_replaced_by_later_edits(self):
        from ffd.tilesets.substitution import mobile_tileset_provider
        from ffd.maps.mc_overrides import set_tileset_build
        provider = mobile_tileset_provider(self.data, with_provenance=True)
        first = provider(5, 0).tobytes()
        set_tileset_build(self.builds, "Chapter9", 1, 2, mc_id=5,
                          palette=[[0, 0, 0], [1, 2, 3]])
        provider(5, 2)
        self.assertIsNone(provider.provenance[(5, 2)].context["build_chapter"])
        self.assertEqual(first, provider(5, 0).tobytes())
        refreshed = mobile_tileset_provider(self.data, with_provenance=True)
        refreshed(5, 2)
        self.assertEqual(refreshed.provenance[(5, 2)].context["build_chapter"], "Chapter9")


class InspectorWidgetTests(unittest.TestCase):
    setUp = map_fixtures.MapWidgetTests.setUp
    choose = map_fixtures.MapWidgetTests.choose
    def test_reused_window_and_android_markers_follow_zoom_and_tab_switch(self):
        view = self.choose("android", self.android.key)
        view._render_context = {"map_key": self.android.key, "parsed": self.android.parsed,
                                "resolve_cell": lambda *_: (5, 0), "tile_size": 32}
        mixed = self.tab.views["android_mobile_ts"]
        mixed._render_context = dict(view._render_context)
        provider = lambda *_: None
        provider.provenance = {}
        with patch.object(self.tab, "mobile_tile_provider", return_value=provider):
            self.tab.inspector.inspect(view, 0, 0, 0)
            window = self.tab.inspector.window
            self.tab.inspector.inspect(view, 0, 0, 0)
            self.assertIs(window, self.tab.inspector.window)
            self.root.update()
            window.geometry("820x620")
            self.root.update()
            bottom = self.tab.inspector.bottom
            self.assertTrue(bottom.winfo_ismapped())
            self.assertLessEqual(bottom.winfo_y() + bottom.winfo_height(), window.winfo_height())
            self.assertEqual(len(view.viewer.canvas.find_withtag("linked-inspection-cell")), 2)
            before = view.viewer.canvas.coords(view.viewer.canvas.find_withtag("linked-inspection-cell")[0])
            view.viewer.zoom_in()
            self.root.update()
            after = view.viewer.canvas.coords(view.viewer.canvas.find_withtag("linked-inspection-cell")[0])
            self.assertEqual(after[2], before[2] * 2)
            self.assertIsNone(self.tab.views["mobile"]._inspection_marker)
            self.tab.notebook.select(mixed)
            self.root.update()
            self.assertIs(window, self.tab.inspector.window)
            self.assertEqual(self.tab.inspector.selection[0], "android_mobile_ts")
            self.assertEqual(len(mixed.viewer.canvas.find_withtag("linked-inspection-cell")), 2)
            self.tab.inspector.close()
            self.assertFalse(view.viewer.canvas.find_withtag("linked-inspection-cell"))

    def test_data_reload_clears_pinned_cell_and_trace_cache(self):
        view = self.choose("android", self.android.key)
        view._render_context = {"map_key": self.android.key, "parsed": self.android.parsed,
                                "resolve_cell": lambda *_: (5, 0), "tile_size": 32}
        provider = lambda *_: None
        provider.provenance = {}
        with patch.object(self.tab, "mobile_tile_provider", return_value=provider):
            self.tab.inspector.inspect(view, 0, 0, 0)
            self.tab.on_data_change()
            self.assertIsNone(self.tab.inspector.selection)
            self.assertIsNone(self.tab._tile_provider)
