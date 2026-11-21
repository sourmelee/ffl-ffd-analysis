"""Palette routing, manual scope and preview/export agreement (no retail files)."""
from copy import deepcopy
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import tempfile
from unittest.mock import patch

from PIL import Image

from ffd.tilesets.matching import effective_bindings, resolve_forward, reverse_candidates
from ffd.tilesets.reconstruction import fingerprint, render_layout
from ffd.tilesets.substitution import mobile_tileset_provider, export_targets
from ffd.sprites.mobile_tile_to_android import (
    lookup_mc_for_cpk, lookup_cpk_for_mc, produce_build_tile, render_tileset_variant,
)
from ffd.maps.mc_overrides import (invert_cpk_to_mc, set_tileset_build, add_custom_palette,
                                  resolve_tileset_build, bound_variants_for_cpk)
from ffd.android_export.tab import AndroidExportTab
from ffd.sprites.converter_tab import SpriteConverterTab
from ffd.maps.tab import MapTab
from ffd.files_io.extract_tab import ExtractTab
from ffd.ports.convert import _tileset
from ffd.ports.android import AndroidBase
from ffd.ports.model import PortItem
from ffd.ports.tab import PortBuilderTab


def record(mc=5, variant=0, sad=10):
    return {"mc_id": mc, "variant": variant, "best_sad": sad}


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class Resolver:
    def __init__(self, files=None):
        self.cpk_index = {1: (0, 0, 1)}

    def get(self, entry, palette=0):
        if entry not in self.cpk_index or palette not in (0, 1):
            return None
        im = Image.new("RGBA", (32, 16))
        im.paste((210, 20 + palette * 100, 30, 255), (0, 0, 16, 16))
        return im

    def get_with_palette(self, entry, colors):
        im = self.get(entry)
        if im is not None:
            im.paste(tuple(colors[1]) + (255,), (0, 0, 16, 16))
        return im

    def get_palette(self, entry, palette=0):
        return 2, [(255, 0, 255), (210, 20 + palette * 100, 30)]


class MatchingTests(unittest.TestCase):
    def test_explicit_layout_moves_art_out_of_an_android_blank_cell(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((90, 40, 10, 255), (32, 0, 96, 32))
        seed = Image.new("RGBA", android.size)
        seed.paste((30, 120, 50, 255), (0, 0, 32, 32))
        seed.paste((30, 70, 20, 255), (32, 0, 64, 32))
        spec = {"name": "Grass layout", "android_sha256": fingerprint(android), "cells": {"1": ["recipe", 0]}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, notes, _ = render_layout(path, None, android, seed=seed)
        self.assertIsNone(result.crop((0, 0, 32, 32)).getbbox())
        self.assertEqual(result.crop((32, 0, 64, 32)).tobytes(), seed.crop((0, 0, 32, 32)).tobytes())
        self.assertEqual(result.crop((64, 0, 96, 32)).tobytes(), android.crop((64, 0, 96, 32)).tobytes())
        self.assertIn("1 Mobile cells, 1 Android fallback cells", notes)

    def test_roof_rows_use_mobile_colors_and_android_outline(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((1, 2, 3, 255), (45, 30, 51, 31))
        android.paste((1, 2, 3, 255), (40, 31, 56, 32))
        seed = Image.new("RGBA", android.size)
        seed.paste((121, 61, 20, 255), (11, 30, 21, 31))
        seed.paste((160, 80, 30, 255), (5, 31, 27, 32))
        spec = {"name": "Roof tip", "android_sha256": fingerprint(android),
                "cells": {"1": ["recipe", 0]}, "fit_outline": [1]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, _, _ = render_layout(path, None, android, seed=seed)
        self.assertEqual(result.getchannel("A").tobytes(), android.getchannel("A").tobytes())
        self.assertEqual(result.getpixel((45, 30)), (121, 61, 20, 255))
        self.assertEqual(result.getpixel((55, 31)), (160, 80, 30, 255))

    def test_layout_reuses_unfilled_mobile_art_from_a_bundled_recipe(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((90, 40, 10, 255), (32, 0, 96, 32))
        donor = Image.new("RGBA", android.size)
        donor.paste((30, 120, 50, 255), (0, 0, 32, 32))
        spec = {
            "name": "Cross-atlas layout", "android_sha256": fingerprint(android),
            "sources": {"forest": {"tileset_recipe": "sunset", "sha256": fingerprint(donor),
                                   "palette_map": {"#1e7832": "#628129"}}},
            "cells": {"1": ["forest", 0], "2": ["forest", 1]},
        }
        provider = unittest.mock.Mock(return_value=donor)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, _, _ = render_layout(path, None, android, fill=False, recipe_provider=provider)
        provider.assert_called_once_with("sunset")
        self.assertEqual(result.getbbox(), (32, 0, 64, 32))
        self.assertEqual(result.getpixel((32, 0)), (98, 129, 41, 255))

    def test_layout_resolves_relative_donor_paths(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((90, 40, 10, 255), (32, 0, 64, 32))
        donor = Image.new("RGBA", android.size)
        donor.paste((30, 120, 50, 255), (64, 0, 96, 32))
        spec = {
            "name": "Shoreline reuse", "android_sha256": fingerprint(android),
            "sources": {"shore": {"tileset_layout": "mc12_2.json", "target": "mc12_2",
                                    "sha256": fingerprint(donor)}},
            "cells": {"1": ["shore", 2]},
        }
        provider = unittest.mock.Mock(return_value=donor)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mc14_2.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, _, _ = render_layout(path, None, android, fill=False, layout_provider=provider)
            provider.assert_called_once_with(path.with_name("mc12_2.json"), "mc12_2")
        self.assertEqual(result.getbbox(), (32, 0, 64, 32))
        self.assertEqual(result.getpixel((32, 0)), (30, 120, 50, 255))

    def test_tile_overlay_keeps_object_and_replaces_selected_ground(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((100, 50, 20, 255), (32, 0, 64, 32))
        seed = Image.new("RGBA", android.size)
        seed.paste((50, 100, 20, 255), (0, 0, 32, 32))
        seed.paste((120, 90, 60, 255), (32, 0, 64, 32))
        spec = {
            "name": "Stump ground", "android_sha256": fingerprint(android), "cells": {},
            "overlays": {"1": {"source": ["recipe", 0], "mask": ["8001"] + ["0000"] * 15}},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, _, _ = render_layout(path, None, android, seed=seed)
        self.assertEqual(result.getbbox(), (32, 0, 64, 32))
        self.assertEqual(result.getpixel((32, 1)), (50, 100, 20, 255))
        self.assertEqual(result.getpixel((63, 1)), (50, 100, 20, 255))
        self.assertEqual(result.getpixel((34, 1)), (120, 90, 60, 255))
        self.assertEqual(result.getpixel((32, 2)), (120, 90, 60, 255))

    def test_tile_overlays_apply_grass_then_water_without_replacing_the_bank(self):
        android = Image.new("RGBA", (512, 512))
        android.paste((100, 50, 20, 255), (0, 0, 32, 32))
        seed = android.copy()
        seed.paste((50, 100, 20, 255), (32, 0, 64, 32))
        seed.paste((20, 80, 120, 255), (64, 0, 96, 32))
        spec = {
            "name": "Lake bank", "android_sha256": fingerprint(android), "cells": {},
            "overlays": {"0": [
                {"source": ["recipe", 1], "mask": ["8000"] * 16},
                {"source": ["recipe", 2], "mask": ["0001"] * 16},
            ]},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layout.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result, _, _ = render_layout(path, None, android, seed=seed)
        self.assertEqual(result.getbbox(), (0, 0, 32, 32))
        self.assertEqual(result.getpixel((1, 1)), (50, 100, 20, 255))
        self.assertEqual(result.getpixel((16, 16)), (100, 50, 20, 255))
        self.assertEqual(result.getpixel((30, 30)), (20, 80, 120, 255))

    def setUp(self):
        self.table = {"Chapter1": {"1": {**record(), "by_palette": {
            "0": record(), "1": record(5, 2, 2)}}}}

    def test_forward_palette_and_legacy_tuple(self):
        self.assertEqual(lookup_mc_for_cpk(self.table, "Chapter 1", 1, 1), (5, 2, "palette"))
        self.assertEqual(lookup_mc_for_cpk(self.table, "Chapter1", 1), (5, 0, "chapter"))

    def test_manual_chapter_suppresses_all_statistical_palettes(self):
        override = {"entries": {"Chapter 1": {"1": record(9, 1)}}}
        bindings = effective_bindings(self.table, override)
        self.assertEqual({(b.mc_id, b.variant) for b in bindings}, {(9, 1)})
        self.assertTrue(all(b.manual for b in bindings))
        self.assertEqual(set(invert_cpk_to_mc(self.table, override)), {(9, 1)})
        self.assertEqual(lookup_cpk_for_mc(self.table, 9, 1, override), ("Chapter1", 1, "exact"))

    def test_manual_palette_replaces_only_its_scope(self):
        override = {"entries": {"Chapter1": {"1": {"by_palette": {"1": record(9, 3)}}}}}
        bindings = effective_bindings(self.table, override)
        self.assertEqual({(b.palette, b.mc_id, b.variant) for b in bindings}, {(0, 5, 0), (1, 9, 3)})
        self.assertNotIn((5, 2), invert_cpk_to_mc(self.table, override))

    def test_manual_priority_is_not_a_zero_score_tie(self):
        self.table["Chapter0"] = {"1": record(5, 2, 0)}
        override = {"entries": {"Chapter1": {"1": {"by_palette": {"1": record(5, 2)}}}}}
        match = reverse_candidates(effective_bindings(self.table, override), 5, 2)[0]
        self.assertEqual((match.chapter, match.palette, match.manual), ("Chapter1", 1, True))

    def test_reverse_retains_distinct_palettes_for_same_target(self):
        self.table["Chapter1"]["1"]["by_palette"]["0"] = record(5, 2, 10)
        matches = reverse_candidates(effective_bindings(self.table), 5, 2)
        self.assertEqual([m.palette for m in matches], [1, 0])

    def test_input_order_and_input_data_are_preserved(self):
        before = deepcopy(self.table)
        a = effective_bindings(self.table)
        self.table["Chapter1"]["1"]["by_palette"] = dict(reversed(list(
            self.table["Chapter1"]["1"]["by_palette"].items())))
        self.assertEqual(a, effective_bindings(self.table))
        self.assertEqual(before, self.table)

    def test_invalid_specific_match_falls_back_to_valid_chapter(self):
        self.table["Chapter1"]["1"]["by_palette"]["1"] = {"mc_id": "bad"}
        self.assertEqual(resolve_forward(self.table, "Chapter1", 1, 1).method, "chapter")

    def test_fallback_is_explicit_and_does_not_import_manual_chapter(self):
        manual = {"entries": {"Chapter1": {"1": record(99)}}}
        m = resolve_forward(self.table, "Missing", 1, 1, manual)
        self.assertEqual((m.mc_id, m.variant, m.method), (5, 2, "aggregate"))
        self.assertEqual(resolve_forward({}, "Missing", 12).method, "numeric_fallback")

    def test_nonfinite_scores_do_not_win(self):
        self.table["Bad"] = {"1": record(8, 0, float("nan"))}
        self.assertEqual(resolve_forward(self.table, None, 1).mc_id, 5)


class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.resolver = Resolver()
        self.original = Image.new("RGBA", (64, 32), (5, 15, 25, 255))
        self.obb = {"mc5_0.png": png(self.original), "mc5_2.png": png(self.original)}

    def test_native_palette_not_destination_variant(self):
        image = produce_build_tile(self.resolver, 1, 5, 2, {}, palette=1, normalize=True,
                                   obb=self.obb)
        self.assertEqual(image.getpixel((0, 0)), (210, 120, 30, 255))
        self.assertEqual(image.getpixel((33, 0)), (0, 0, 0, 0))
        self.assertEqual(image.size, (64, 32))

    def test_build_keeps_authored_palette_and_remaps(self):
        builds = {}
        set_tileset_build(builds, "Chapter9", 1, 2, palette=[[0, 0, 0], [1, 2, 3]],
                          cell_map={"1,0": {"mobile_col": 0, "mobile_row": 0}})
        image = produce_build_tile(self.resolver, 1, 5, 2, builds, palette=1,
                                   normalize=True, obb=self.obb, strategy="verbatim")
        self.assertEqual(image.getpixel((33, 0)), (1, 2, 3, 255))

    def test_legacy_mc79_recipe_does_not_corrupt_mc9_style_destination(self):
        builds = {}
        set_tileset_build(builds, "Chapter4", 1, 0, palette=[[0, 0, 0], [1, 2, 3]],
                          note="build for mc79_0")
        image = produce_build_tile(self.resolver, 1, 9, 0, builds, normalize=True)
        self.assertEqual(image.getpixel((0, 0)), (210, 20, 30, 255))
        intended = produce_build_tile(self.resolver, 1, 79, 0, builds, normalize=True)
        self.assertEqual(intended.getpixel((0, 0)), (1, 2, 3, 255))

    def test_incompatible_palette_size_skips_all_recipe_edits(self):
        builds = {}
        set_tileset_build(builds, "Chapter4", 1, 0, mc_id=5,
                          palette=[[0, 0, 0], [1, 2, 3], [4, 5, 6]],
                          cell_map={"1,0": {"mobile_col": 0, "mobile_row": 0}})
        image = produce_build_tile(self.resolver, 1, 5, 0, builds, normalize=True, obb=self.obb)
        self.assertEqual(image.getpixel((0, 0)), (210, 20, 30, 255))
        self.assertEqual(image.getpixel((33, 0)), (0, 0, 0, 0))
        self.assertEqual(resolve_tileset_build(builds, 1, 0, mc_id=5, palette_size=3)[0], "Chapter4")

    def test_explicit_destination_precedes_legacy_note(self):
        builds = {}
        set_tileset_build(builds, "Chapter4", 1, 0, mc_id=5, note="build for mc79_0")
        self.assertEqual(builds["builds"]["Chapter4"]["1"]["0"]["mc_id"], 5)
        self.assertEqual(resolve_tileset_build(builds, 1, 0, mc_id=79), (None, None))
        self.assertEqual(bound_variants_for_cpk(builds, 1, mc_id=79), set())
        self.assertEqual(bound_variants_for_cpk(builds, 1, mc_id=5), {0})

    def test_highest_eligible_build_wins_instead_of_wrong_destination(self):
        builds = {}
        set_tileset_build(builds, "Chapter1", 1, 0, mc_id=5)
        set_tileset_build(builds, "Chapter9", 1, 0, mc_id=79)
        self.assertEqual(resolve_tileset_build(builds, 1, 0, mc_id=5)[0], "Chapter1")
        # Unscoped compatibility callers retain the legacy selection policy.
        self.assertEqual(resolve_tileset_build(builds, 1, 0)[0], "Chapter9")

    def test_fill_is_opt_in_for_map_provider(self):
        image = produce_build_tile(self.resolver, 1, 5, 2, {}, palette=1, normalize=True,
                                   obb=self.obb, fill_from_android=True)
        self.assertEqual(image.getpixel((33, 0)), (5, 15, 25, 255))

    def test_failed_build_is_not_reported_as_successful_native_sheet(self):
        with patch("ffd.sprites.mobile_tile_to_android.convert_mobile_tileset_to_android",
                   side_effect=ValueError("broken recipe")):
            with self.assertRaisesRegex(ValueError, "broken recipe"):
                produce_build_tile(self.resolver, 1, 5, 0, {}, normalize=True)

    def test_render_does_not_mutate_a_reused_spec(self):
        spec = {"android_target": {"output_size": [512, 512]}}
        before = deepcopy(spec)
        render_tileset_variant(self.resolver.get(1), self.original, self.original,
            mc_id=5, variant=0, fill=False, strategy="native", obb=self.obb, spec=spec)
        self.assertEqual(before, spec)

    def test_custom_palette_bypasses_android_verbatim_and_recolour(self):
        for strategy in ("verbatim", "swap", "nearest"):
            image = render_tileset_variant(self.resolver.get(1, 1), self.original, self.original,
                mc_id=5, variant=2, fill=False, strategy=strategy, obb=self.obb,
                custom_palette=True)
            self.assertEqual(image.getpixel((0, 0)), (210, 120, 30, 255))


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        from ffd.ports.model import PortSet
        catalog = patch("ffd.ports.approved.approved_catalog", return_value=PortSet())
        older = patch("ffd.ports.approved.OLDER_TILESETS", set())
        catalog.start()
        older.start()
        self.addCleanup(catalog.stop)
        self.addCleanup(older.stop)
        self.table = {"Actual": {"1": {**record(), "by_palette": {
            "0": record(), "1": record(5, 2, 2)}}}}
        self.override, self.builds = {}, {}
        self.original = Image.new("RGBA", (64, 32), (5, 15, 25, 255))
        self.obb = {"mc5_0.png": png(self.original), "mc5_2.png": png(self.original)}
        self.data = SimpleNamespace(sp_slots={"Prologue": {"dummy": b"test"}},
            sp_paths={"Prologue": Path("Actual.sp")}, obb_files=self.obb,
            cpk_to_mc=lambda: self.table, cpk_to_mc_overrides=lambda: self.override,
            custom_palettes=lambda: self.builds)
        self.patch_resolver = patch("ffd.tilesets.substitution.MobileTilesetResolver", Resolver)
        self.patch_resolver.start()
        self.patch_count = patch("ffd.sprites.mobile_tile_to_android.count_cpk_palettes", return_value=2)
        self.patch_count.start()
        self.addCleanup(self.patch_resolver.stop)
        self.addCleanup(self.patch_count.stop)

    def test_maps_extraction_and_batch_choose_identical_palette(self):
        fake = SimpleNamespace(data=self.data)
        map_image = MapTab._collect_android_with_mobile_tilesets(fake)(5, 2)
        extracted = ExtractTab._make_mobile_ts_cache_for_extract(fake)(5, 2)
        batch = mobile_tileset_provider(self.data, strategy="native")(5, 2)
        self.assertEqual(map_image.tobytes(), extracted.tobytes())
        self.assertEqual(batch.tobytes(), map_image.tobytes())
        self.assertEqual(batch.getpixel((0, 0)), (210, 120, 30, 255))

    def test_unloaded_best_candidate_does_not_hide_loaded_alternative(self):
        self.table["Absent"] = {"1": record(5, 2, 0)}
        provider = mobile_tileset_provider(self.data)
        self.assertIsNotNone(provider(5, 2))
        self.assertEqual(provider.resolutions[(5, 2)].chapter, "Actual")

    def test_best_available_other_variant_is_tried(self):
        self.table["Absent"] = {"1": record(5, 3, 0)}
        self.table["Actual"]["1"]["by_palette"] = {"1": record(5, 3, 2)}
        provider = mobile_tileset_provider(self.data)
        self.assertIsNotNone(provider(5, 4))
        self.assertEqual(provider.resolutions[(5, 4)].chapter, "Actual")

    def test_aggregate_fallback_renders_the_loaded_source_and_keeps_evidence_origin(self):
        self.table = {"Absent": {"1": record(5)}}
        provider = mobile_tileset_provider(self.data)
        self.assertIsNotNone(provider(5))
        binding = provider.resolutions[(5, 0)]
        self.assertEqual((binding.chapter, binding.evidence_chapter, binding.method),
                         ("Actual", "Absent", "aggregate"))

    def test_manual_reassignment_is_not_resurrected_by_numeric_fallback(self):
        self.table = {"Actual": {"1": record(1)}}
        self.override = {"entries": {"Actual": {"1": record(9)}}}
        provider = mobile_tileset_provider(self.data)
        self.assertIsNone(provider(1))
        self.assertIsNotNone(provider(9))

    def test_manual_gui_alias_suppresses_statistic_under_loaded_filename(self):
        self.table = {"Actual": {"1": record(1)}}
        self.override = {"entries": {"Prologue": {"1": record(9)}}}
        provider = mobile_tileset_provider(self.data)
        self.assertIsNone(provider(1))
        self.assertIsNotNone(provider(9))
        self.assertEqual(provider.resolutions[(9, 0)].chapter, "Actual")

    def test_secondary_source_provider_accepts_loaded_filename_alias(self):
        from ffd.sprites.mobile_tile_to_android import make_source_provider
        with patch("ffd.tilesets.parser.MobileTilesetResolver", Resolver):
            provider = make_source_provider(self.data.sp_slots, self.data.sp_paths)
            self.assertEqual(provider("Actual", 1, 1).getpixel((0, 0)), (210, 120, 30, 255))

    def test_port_builder_keeps_matched_variant_and_filename_alias(self):
        target = PortBuilderTab._default_target(SimpleNamespace(data=self.data),
            "tileset", "Prologue", "cpk", 1, 1)
        self.assertEqual(target, {"id": 5, "variant": 2, "mode": "replace"})

    def _recipe_fixture(self, approved):
        from ffd.maps.seam_analysis import crop_fingerprint
        source = Image.new("RGBA", (256, 256), (1, 2, 3, 255))
        original = Image.new("RGBA", (512, 512), (8, 9, 10, 255))
        self.obb["mc6_0.png"] = png(original)
        bundle = {"native_sources": {"Actual/1/0": crop_fingerprint(source)}, "recipes": {
            "fixture": {"label": "Fixture", "target": [6, 0], "approved": approved,
                        "operation": "copy", "sources": [["Actual", 1, 0]],
                        "android_sha256": crop_fingerprint(original),
                        "result_sha256": crop_fingerprint(source.resize(original.size))}}}
        patcher = patch("ffd.tilesets.recipes._bundle", return_value=bundle)
        patcher.start()
        self.addCleanup(patcher.stop)
        return source

    def test_bundled_default_is_exported_and_saved_project_build_takes_priority(self):
        source = self._recipe_fixture(approved=True)
        with patch("ffd.tilesets.substitution.make_source_provider", return_value=lambda *_: source):
            provider = mobile_tileset_provider(self.data, with_provenance=True)
            self.assertIn((6, 0), export_targets(provider, self.obb, self.builds, False))
            self.assertEqual(provider(6).getpixel((0, 0)), (1, 2, 3, 255))
            self.assertEqual(provider.provenance[(6, 0)].context["recipe"], "fixture")

            set_tileset_build(self.builds, "Actual", 1, 0, mc_id=6)
            provider = mobile_tileset_provider(self.data, with_provenance=True)
            self.assertEqual(provider(6).getpixel((0, 0)), (210, 20, 30, 255))
            self.assertEqual(provider.provenance[(6, 0)].context["build_chapter"], "Actual")

    def test_named_review_recipe_requires_an_explicit_port_and_verified_source(self):
        from ffd.tilesets.recipes import RecipeUnavailable
        source = self._recipe_fixture(approved=False)
        self.assertIsNone(mobile_tileset_provider(self.data)(6))
        port = PortItem("tileset", {"slot": "Prologue", "entry": 1, "palette": 0}, {"id": 6})
        sources = SimpleNamespace(slots=self.data.sp_slots, tile_resolver=lambda _: Resolver(),
                                  tileset=lambda *_: source)
        ctx = {"sp_paths": self.data.sp_paths}
        base = AndroidBase(proper=self.obb)
        options = {"tileset_recipe": "fixture", "fill_from_android": False}
        with patch("ffd.sprites.mobile_tile_to_android.make_source_provider", return_value=lambda *_: source):
            output, notes, _ = _tileset(port, sources, base, options, ctx)
        self.assertEqual(output.getpixel((0, 0)), (1, 2, 3, 255))
        self.assertIn("Review candidate", notes)
        with patch("ffd.sprites.mobile_tile_to_android.make_source_provider", return_value=lambda *_: None):
            with self.assertRaisesRegex(RecipeUnavailable, "Actual CPK1 palette 0"):
                _tileset(port, sources, base, options, ctx)

    def test_recipe_applies_nested_bases_and_rejects_cycles(self):
        from ffd.maps.seam_analysis import crop_fingerprint
        from ffd.tilesets.recipes import render_recipe

        source = Image.new("RGBA", (256, 256))
        color = (1, 2, 3, 255)
        source.paste(color, (0, 0, 16, 16))
        expected = source.copy()
        expected.paste(color, (16, 0, 48, 16))
        reference = Image.new("RGBA", (512, 512))
        common = {"sources": [["Actual", 1, 0]], "android_sha256": crop_fingerprint(reference)}
        registry = {
            "root": dict(common, label="Root", target=[5, 0], operation="remap",
                         parameters={"cells": {"1": 0}}),
            "middle": dict(common, label="Middle", target=[6, 0], operation="remap",
                           parameters={"cells": {"2": 0}}, base_recipe="root"),
            "approved": dict(common, label="Approved", target=[7, 0], operation="copy", base_recipe="middle",
                             result_sha256=crop_fingerprint(expected.resize(reference.size, Image.Resampling.NEAREST))),
        }
        bundle = {"recipes": registry, "native_sources": {"Actual/1/0": crop_fingerprint(source)}}
        providers = (lambda *_: source, lambda *_: reference)
        with patch("ffd.tilesets.recipes._bundle", return_value=bundle):
            donor = render_recipe("approved", *providers, as_donor=True)
            self.assertEqual(donor.getpixel((32, 0)), color)
            self.assertEqual(donor.getpixel((64, 0)), color)
            result = render_recipe("approved", *providers)
            self.assertIsNone(result.getchannel("A").getbbox())
            registry["root"]["base_recipe"] = "approved"
            with self.assertRaisesRegex(ValueError, "cycle in its base recipes"):
                render_recipe("approved", *providers)

    def test_bulk_approved_action_uses_catalog_and_preserves_existing_choices(self):
        from ffd.ports.model import PortSet, target_stem

        tileset = PortItem("tileset", {"slot": "Actual", "entry": 1, "palette": 2},
                           {"id": 6, "variant": 1}, {"tileset_layout": "approved.json"})
        monster = PortItem("monster", {"slot": "Actual", "entry": 2, "palette": 3},
                           {"id": 2, "variant": 3})
        catalog = PortSet(items=[tileset, monster])
        items = [PortItem("tileset", {"slot": "Prologue", "entry": 2}, {"id": 6, "variant": 1})]
        sources = SimpleNamespace(slots={"Prologue": {"cpk.dat": b"fixture"}})
        base = SimpleNamespace(stems=lambda: {"mc6_1", "mon2_3"})
        session = SimpleNamespace(sources=lambda: sources, base=lambda: base,
                                  ctx=lambda: {"sp_paths": {"Prologue": "Actual.sp"}},
                                  portset=SimpleNamespace(items=items))
        tab = SimpleNamespace(sess=session,
                              cget=lambda _: "", configure=lambda **_: None, update_idletasks=lambda: None,
                              _append_batch=items.extend)
        with patch("ffd.ports.approved.approved_catalog", return_value=catalog), \
                patch("ffd.ports.convert.convert_item", return_value=SimpleNamespace(extra=[])), \
                patch("ffd.ports.tab.messagebox.showinfo"):
            PortBuilderTab._add_approved_conversions(tab)
            self.assertEqual([target_stem(item) for item in items[1:]], ["mc6_1", "mon2_3"])
            self.assertEqual([item.enabled for item in items], [True, False, True])
            self.assertEqual(items[2].source["palette"], 3)
            PortBuilderTab._add_approved_conversions(tab)
            self.assertEqual(len(items), 3)

    def test_mixed_maps_use_exact_approved_palette_and_hold_old_recipes(self):
        from ffd.ports.model import PortSet
        from ffd.ports.sources import MobileSources

        item = PortItem("tileset", {"slot": "Actual", "entry": 1, "palette": 2},
                        {"id": 5, "variant": 2}, {"tileset_layout": "approved.json"})
        self.data.sp_paths = {"Prologue": "Actual.sp"}
        replacement = Image.new("RGBA", (512, 512), (23, 42, 11, 255))
        with patch("ffd.ports.approved.approved_catalog", return_value=PortSet(items=[item])), \
             patch("ffd.ports.session.local_scratchpad_paths", return_value={}), \
             patch("ffd.ports.approved.OLDER_TILESETS", {(5, 0)}), \
             patch("ffd.ports.convert.convert_item", return_value=SimpleNamespace(image=replacement)) as convert:
            provider = mobile_tileset_provider(self.data, use_bundled=False, use_approved=True)
            self.assertIs(provider(5, 2), replacement)
            self.assertEqual(provider.resolutions[(5, 2)].method, "approved_conversion")
            self.assertIsInstance(convert.call_args.args[1], MobileSources)
            self.assertEqual(convert.call_args.args[0].source["palette"], 2)
            self.assertIn((5, 0), provider.pending_review)
            self.assertEqual(provider(5, 0).getpixel((0, 0)), self.original.getpixel((0, 0)))
            convert.assert_called_once()

    def test_explicit_port_and_map_match_when_fill_policy_matches(self):
        sources = SimpleNamespace(slots=self.data.sp_slots,
            tile_resolver=lambda slot: Resolver(), tileset=lambda slot, entry, palette: Resolver().get(entry, palette))
        port = PortItem("tileset", {"slot": "Prologue", "entry": 1, "palette": 1}, {"id": 5, "variant": 2})
        image, _notes, _src = _tileset(port, sources, AndroidBase(proper=self.obb),
            {"fill_from_android": False}, {})
        self.assertEqual(image.tobytes(), mobile_tileset_provider(self.data)(5, 2).tobytes())

    def test_export_plan_includes_native_palette_targets_and_explicit_builds(self):
        set_tileset_build(self.builds, "Prologue", 1, 7)
        provider = mobile_tileset_provider(self.data)
        self.assertEqual(export_targets(provider, self.obb, self.builds, False), [(5, 0), (5, 7)])
        self.assertEqual(export_targets(provider, self.obb, self.builds, True), [(5, 0), (5, 2), (5, 7)])

    def test_export_plan_does_not_attach_foreign_build_variant_to_target(self):
        set_tileset_build(self.builds, "Prologue", 1, 7, note="build for mc79_7")
        provider = mobile_tileset_provider(self.data)
        self.assertNotIn((5, 7), export_targets(provider, self.obb, self.builds, False))

    def test_port_notes_and_pixels_do_not_claim_a_foreign_build(self):
        set_tileset_build(self.builds, "Chapter4", 1, 2, note="build for mc79_2",
                          palette=[[0, 0, 0], [1, 2, 3]])
        sources = SimpleNamespace(slots=self.data.sp_slots,
            tile_resolver=lambda slot: Resolver(), tileset=lambda slot, entry, palette: Resolver().get(entry, palette))
        port = PortItem("tileset", {"slot": "Prologue", "entry": 1, "palette": 1}, {"id": 5, "variant": 2})
        image, notes, _src = _tileset(port, sources, AndroidBase(proper=self.obb),
            {"fill_from_android": False}, {"tileset_builds": self.builds})
        self.assertEqual(image.getpixel((0, 0)), (210, 120, 30, 255))
        self.assertFalse(any("saved tileset build" in note for note in notes))

    def test_registered_custom_palette_is_not_silently_rendered_as_native_zero(self):
        add_custom_palette(self.builds, "Prologue", 1, [[0, 0, 0], [11, 22, 33]])
        self.override = {"entries": {"Prologue": {"1": {"by_palette": {"2": record(9)}}}}}
        image = mobile_tileset_provider(self.data)(9)
        self.assertEqual(image.getpixel((0, 0)), (11, 22, 33, 255))

    def test_converter_reverse_selection_carries_palette_and_loaded_filename(self):
        var = lambda initial: SimpleNamespace(value=initial)
        selection, palette = var(""), var("0")
        selection.get = lambda: selection.value
        selection.set = lambda v: setattr(selection, "value", v)
        palette.set = lambda v: setattr(palette, "value", v)
        fake = SimpleNamespace(data=self.data, _is_link_enabled=lambda: True,
            _get_overrides=lambda: {}, _mobile_pick_options=[
                {"sp_slot": "Prologue", "cpk_entry": 1, "label": "Loaded"}],
            _mobile_pick_var=selection, _tileset_mobile_palette_var=palette,
            _on_mobile_pick_selected=lambda: None, _on_tileset_mobile_palette_change=lambda: None,
            _status=SimpleNamespace(config=lambda **kw: None))
        SpriteConverterTab._auto_match_mobile_tileset(fake, 5, 2)
        self.assertEqual((selection.value, palette.value), ("Loaded", "1"))
        self.assertFalse(fake._suppress_auto_match)

    def test_mass_export_writes_the_matched_variant_instead_of_forcing_zero(self):
        self.override = {"entries": {"Actual": {"1": record(5, 2)}}}
        fake = SimpleNamespace(data=self.data,
            _mt_fill_from_android=SimpleNamespace(get=lambda: False),
            _mt_palette_strategy=SimpleNamespace(get=lambda: "native"),
            _mt_include_variants=SimpleNamespace(get=lambda: False),
            _mt_skip_existing=SimpleNamespace(get=lambda: True), _mt_logln=lambda text: None)
        with tempfile.TemporaryDirectory() as directory:
            AndroidExportTab._mt_impl(fake, directory)
            self.assertEqual([p.name for p in Path(directory).iterdir()], ["mc5_2.png"])
            image = Image.open(Path(directory) / "mc5_2.png")
            self.assertEqual(image.getpixel((0, 0)), (210, 20, 30, 255))
            image.close()


if __name__ == "__main__":
    unittest.main()
