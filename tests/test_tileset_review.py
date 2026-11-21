"""Coverage review, explicit recipe scope and opt-in palette adaptation."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.maps.mc_overrides import set_tileset_build, resolve_tileset_build, bound_variants_for_cpk
from ffd.maps.gap_review import classify_tile, review_map, open_review
from ffd.tilesets.provenance import TileProvenance
from ffd.tilesets.editor_settings import editor_metadata, restore_editor_settings, check_destination, open_settings
from ffd.tilesets.review import review_sheet
from ffd.tilesets.substitution import mobile_tileset_provider
from ffd.sprites.mobile_tile_to_android import convert_mobile_tileset_to_android, produce_build_tile, render_tileset_variant
from ffd.sprites.converter_tab import SpriteConverterTab
from ffd.ports.convert import _tileset
from ffd.ports.android import AndroidBase
from ffd.ports.model import PortItem
from tests import test_tileset_matching as fixtures
from tests import test_map_linking as map_fixtures


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.data = {}
        set_tileset_build(self.data, "Chapter9", 1, 0, mc_id=5)

    def test_new_owner_recipe_wins_without_changing_legacy_elsewhere(self):
        set_tileset_build(self.data, "Prologue", 1, 0, mc_id=5,
                          sharing={"mode": "source", "owner": "ChapterOnline"})
        for identity, expected in (("ChapterOnline", "Prologue"), ("Chapter1", "Chapter9"), (None, "Chapter9")):
            self.assertEqual(resolve_tileset_build(self.data, 1, 0, mc_id=5, source_identity=identity)[0], expected)

    def test_selected_sources_and_owner_have_priority_over_shared_recipes(self):
        set_tileset_build(self.data, "Prologue", 1, 0, mc_id=5,
                          sharing={"mode": "selected", "owner": "A", "chapters": ["B"]})
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, source_identity="B")[0], "Prologue")
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, source_identity="C")[0], "Chapter9")
        set_tileset_build(self.data, "Chapter1", 1, 0, mc_id=5,
                          sharing={"mode": "source", "owner": "B"})
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, source_identity="B")[0], "Chapter1")

    def test_destination_and_palette_guards_still_apply_to_explicit_shares(self):
        set_tileset_build(self.data, "Prologue", 1, 0, mc_id=79, palette=[[1, 2, 3]],
                          sharing={"mode": "selected", "owner": "A", "chapters": ["B"]})
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, mc_id=5, source_identity="B")[0], "Chapter9")
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, mc_id=79, palette_size=2, source_identity="B"), (None, None))

    def test_foreign_destination_save_guard_preserves_authored_recipe(self):
        before = deepcopy(self.data)
        with self.assertRaisesRegex(ValueError, "belongs to mc5"):
            check_destination(self.data, "Chapter9", 1, 0, 79)
        self.assertEqual(self.data, before)

    def test_unknown_scope_does_not_share(self):
        set_tileset_build(self.data, "Chapter9", 1, 0, sharing={"mode": "future"})
        self.assertEqual(resolve_tileset_build(self.data, 1, 0, source_identity="Chapter9"), (None, None))

    def test_export_variant_planning_respects_source_scope(self):
        set_tileset_build(self.data, "Prologue", 1, 3, mc_id=5,
                          sharing={"mode": "source", "owner": "Actual"})
        self.assertEqual(bound_variants_for_cpk(self.data, 1, mc_id=5, source_identity="Actual"), {0, 3})
        self.assertEqual(bound_variants_for_cpk(self.data, 1, mc_id=5, source_identity="Other"), {0})

    def test_editor_source_identity_and_restoring_legacy_are_explicit(self):
        editor = SimpleNamespace(data=SimpleNamespace(sp_paths={"Prologue": Path("Actual.sp")}),
            _get_current_mobile_pick=lambda: {"sp_slot": "Prologue", "cpk_entry": 1},
            _tileset_variant_idx=0, _tileset_mc_id=5, _spec={})
        meta = editor_metadata(editor)
        self.assertEqual(meta["sharing"], {"mode": "source", "owner": "Actual"})
        restore_editor_settings(editor, {})
        self.assertEqual(editor_metadata(editor)["sharing"], {"mode": "legacy"})
        editor._tileset_variant_idx = 1
        self.assertEqual(editor_metadata(editor)["sharing"]["mode"], "source")
        self.assertEqual(editor_metadata(editor)["palette_adaptation"]["mode"], "none")


class AdaptationTests(unittest.TestCase):
    def setUp(self):
        self.mobile = Image.new("RGBA", (32, 16))
        self.mobile.paste((200, 40, 20, 255), (0, 0, 16, 16))
        self.android = Image.new("RGBA", (96, 32), (20, 100, 200, 255))
        self.spec = {"android_target": {"output_size": [96, 32], "fill_from_android": True,
            "force_android_cells": ["1,0"], "palette_adaptation": {"mode": "nearest_android", "strength": 50}}}

    def test_strength_blends_mobile_only_and_keeps_android_and_alpha(self):
        trace = TileProvenance()
        before = deepcopy(self.spec)
        out = convert_mobile_tileset_to_android(self.mobile, self.spec, self.android, trace=trace)
        self.assertEqual(out.getpixel((0, 0)), (110, 70, 110, 255))
        self.assertEqual(out.getpixel((32, 0)), self.android.getpixel((32, 0)))
        self.assertEqual(out.getpixel((64, 0)), self.android.getpixel((64, 0)))
        self.assertIn("50%", trace.adaptation)
        self.assertEqual(self.spec, before)
        self.assertEqual(self.mobile.getpixel((0, 0)), (200, 40, 20, 255))

    def test_remap_donors_are_adapted_and_transparency_is_unchanged(self):
        donor = Image.new("RGBA", (16, 16), (220, 60, 40, 128))
        spec = deepcopy(self.spec)
        spec["android_target"].update(force_android_cells=[], fill_from_android=False)
        spec["cell_map"] = {"1,0": {"mobile_col": 0, "mobile_row": 0, "src_chapter": "Other", "src_cpk": 2}}
        plain = deepcopy(spec)
        plain["android_target"].pop("palette_adaptation")
        get = lambda *_: donor
        base = convert_mobile_tileset_to_android(self.mobile, plain, self.android, source_provider=get)
        adapted = convert_mobile_tileset_to_android(self.mobile, spec, self.android, source_provider=get)
        self.assertEqual(base.getchannel("A").tobytes(), adapted.getchannel("A").tobytes())
        self.assertNotEqual(base.getpixel((32, 0)), adapted.getpixel((32, 0)))
        self.assertEqual(adapted.getpixel((64, 0))[3], 0)

    def test_disabled_adaptation_is_byte_identical_and_missing_reference_is_explained(self):
        disabled = deepcopy(self.spec)
        disabled["android_target"]["palette_adaptation"]["mode"] = "none"
        plain = deepcopy(disabled)
        plain["android_target"].pop("palette_adaptation")
        self.assertEqual(convert_mobile_tileset_to_android(self.mobile, disabled, self.android).tobytes(),
                         convert_mobile_tileset_to_android(self.mobile, plain, self.android).tobytes())
        trace = TileProvenance()
        convert_mobile_tileset_to_android(self.mobile, self.spec, trace=trace)
        self.assertIn("missing", trace.context["adaptation_warning"])

    def test_explicit_adaptation_supersedes_legacy_variant_pass_through(self):
        out = render_tileset_variant(self.mobile, self.android, self.android, mc_id=5, variant=2,
            fill=True, strategy="verbatim", obb={}, spec=self.spec)
        self.assertEqual(out.getpixel((0, 0)), (110, 70, 110, 255))


class ConsumerTests(unittest.TestCase):
    setUp = fixtures.ConsumerTests.setUp

    def test_editor_save_persists_settings_and_authored_remaps_without_recoloring_palette(self):
        self.data.save_custom_palettes = lambda: True
        editor = SimpleNamespace(data=self.data, _spec={"cell_map": {"1,0": {"mobile_col": 0, "mobile_row": 0}}},
            _get_current_mobile_pick=lambda: {"sp_slot": "Prologue", "cpk_entry": 1},
            _tileset_variant_idx=0, _tileset_mc_id=5,
            _cur_mobile_palette_idx=lambda: 0, _cpk_native_palette_count=lambda *_: 2,
            _t_fill_from_android=SimpleNamespace(get=lambda: False), _status=SimpleNamespace(config=lambda **_: None))
        editor_metadata(editor)
        editor._spec["android_target"]["palette_adaptation"] = {"mode": "nearest_android", "strength": 35}
        with patch("ffd.tilesets.parser.MobileTilesetResolver", fixtures.Resolver), \
             patch("ffd.sprites.converter_tab.messagebox.showerror") as errors:
            SpriteConverterTab._save_tileset_build(editor)
            errors.assert_not_called()
        saved = self.builds["builds"]["Prologue"]["1"]["0"]
        self.assertEqual(saved["sharing"], {"mode": "source", "owner": "Actual"})
        self.assertEqual(saved["palette_adaptation"], {"mode": "nearest_android", "strength": 35})
        self.assertEqual(saved["palette"][1], [210, 20, 30])
        self.assertEqual(saved["cell_map"], editor._spec["cell_map"])

    def test_actual_filename_scope_and_adaptation_agree_in_maps_ports_and_preview(self):
        sharing = {"mode": "source", "owner": "Actual"}
        adaptation = {"mode": "nearest_android", "strength": 50}
        set_tileset_build(self.builds, "Prologue", 1, 0, mc_id=5, sharing=sharing,
                          palette_adaptation=adaptation, fill_from_android=True)
        snapshot = deepcopy(self.builds)
        mapped = mobile_tileset_provider(self.data, with_provenance=True)(5)
        port = PortItem(kind="tileset", source={"slot": "Prologue", "entry": 1}, target={"id": 5})
        sources = SimpleNamespace(slots=self.data.sp_slots, tile_resolver=lambda *_: fixtures.Resolver(),
                                  tileset=lambda *_: fixtures.Resolver().get(1))
        converted, notes, _src = _tileset(port, sources, AndroidBase(proper=self.obb), {},
            {"tileset_builds": self.builds, "sp_paths": self.data.sp_paths})
        preview_spec = {"android_target": {"palette_adaptation": adaptation}}
        preview = render_tileset_variant(fixtures.Resolver().get(1), self.original, self.original,
            mc_id=5, variant=0, fill=True, strategy="verbatim", obb=self.obb, spec=preview_spec)
        self.assertEqual(mapped.tobytes(), converted.tobytes())
        self.assertEqual(mapped.tobytes(), preview.tobytes())
        self.assertEqual(mapped.getpixel((0, 0)), (107, 17, 27, 255))
        self.assertTrue(any("saved tileset build" in note for note in notes))
        self.assertEqual(self.builds, snapshot)
        other = produce_build_tile(fixtures.Resolver(), 1, 5, 0, self.builds, obb=self.obb,
                                   normalize=True, source_identity="Other")
        self.assertEqual(other.getpixel((0, 0)), (210, 20, 30, 255))


class GapTests(unittest.TestCase):
    def setUp(self):
        self.blank = Image.new("RGBA", (32, 32))
        self.opaque = Image.new("RGBA", (32, 32), (0, 0, 0, 255))

    def test_black_is_visible_and_transparent_on_both_is_not_a_gap(self):
        self.assertEqual(classify_tile(self.opaque, self.blank)["category"], "gap")
        self.assertIsNone(classify_tile(self.blank, self.blank))
        self.assertIsNone(classify_tile(self.opaque, self.opaque))

    def test_animation_and_missing_reference_are_inconclusive(self):
        self.assertEqual(classify_tile(self.opaque, self.blank, animated=True)["category"], "animation")
        self.assertEqual(classify_tile(None, self.blank)["category"], "warning")
        self.assertEqual(classify_tile(self.opaque, None)["category"], "missing")

    def test_android_fill_is_not_reported_as_recovered_mobile_art(self):
        trace = TileProvenance()
        convert_mobile_tileset_to_android(self.blank.resize((16, 16)),
            {"android_target": {"output_size": [32, 32], "fill_from_android": True}}, self.opaque, trace=trace)
        issue = classify_tile(self.opaque, trace.output, trace.describe(0, 0))
        self.assertEqual(issue["category"], "android")
        self.assertEqual(review_sheet(self.opaque, trace.output, trace)[0]["category"], "android")

    def test_map_review_uses_visible_planes_overrides_and_groups_occurrences(self):
        sheet = Image.new("RGBA", (64, 32))
        sheet.paste((10, 20, 30, 255), (0, 0, 32, 32))
        original = Image.new("RGBA", (64, 32), (10, 20, 30, 255))
        provider = lambda mc, var: sheet if (mc, var) == (7, 2) else None
        provider.provenance, provider.resolutions = {}, {}
        context = {"map_key": "test", "parsed": {"w": 4, "h": 1,
            "layers": [[(0, 0, 0), (0, 0, 1), (0, 0, 1), (0, 1, 0)], []]},
            "resolve_cell": lambda *_: (5, 0), "overrides": {(5, 0): (7, 2)}}
        groups = review_map(context, provider, {"mc7_2.png": fixtures.png(original)})
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["target"], (7, 2))
        self.assertEqual(groups[0]["positions"], [(1, 0), (2, 0)])
        self.assertEqual(groups[0]["layer"], 0)


class ReviewWidgetTests(unittest.TestCase):
    setUp = map_fixtures.MapWidgetTests.setUp
    choose = map_fixtures.MapWidgetTests.choose

    def test_gap_overlay_is_default_zoom_aware_and_does_not_change_image(self):
        view = self.choose("android_mobile_ts", self.android.key)
        view._gap_groups = [{"category": "gap", "map_key": self.android.key, "layer": 0,
            "positions": [(1, 1)], "target": (5, 0), "tile": 1, "reason": "test"}]
        before = view.viewer._img.tobytes()
        self.assertTrue(view._gap_highlight.get())
        view._draw_cell_marker()
        canvas = view.viewer.canvas
        first = canvas.coords(canvas.find_withtag("coverage-review")[0])
        view.viewer.zoom_in()
        second = canvas.coords(canvas.find_withtag("coverage-review")[0])
        self.assertEqual(second[0], first[0] * 2 - 1)
        self.assertEqual(before, view.viewer._img.tobytes())
        view._gap_highlight.set(False)
        view._draw_cell_marker()
        self.assertFalse(canvas.find_withtag("coverage-review"))
        win = open_review(view)
        self.root.update()
        self.assertTrue(win.winfo_exists())
        win.destroy()

    def test_settings_dialog_controls_fit_and_preview_is_reversible(self):
        editor = self.tab.views["android"]
        editor._get_current_mobile_pick = lambda: {"sp_slot": "Prologue", "cpk_entry": 1}
        editor._tileset_variant_idx, editor._tileset_mc_id, editor._spec = 0, 5, {}
        editor._draw_preview_tileset = lambda: None
        editor._status = SimpleNamespace(config=lambda **_: None)
        win = open_settings(editor)
        self.root.update()
        buttons = [child for frame in win.winfo_children() for child in frame.winfo_children()
                   if child.winfo_class() == "TButton"]
        apply = next(button for button in buttons if button.cget("text") == "Apply to preview")
        apply.invoke()
        self.root.update()
        self.assertEqual(editor._spec["sharing"]["mode"], "source")
        self.assertLess(apply.winfo_rooty() + apply.winfo_height(), win.winfo_rooty() + win.winfo_height())
        win.destroy()

    def test_active_converter_toolbar_exposes_review_controls(self):
        from ffd.data.ffdata import FFData
        editor = SpriteConverterTab(self.root, FFData())
        editor.pack(fill="both", expand=True)
        editor._source_type.set("Tilesets")
        editor._on_source_type_change()
        self.root.update()
        labels = []
        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() in ("TButton", "TCheckbutton"):
                    labels.append(child.cget("text"))
                walk(child)
        walk(editor._tileset_bar)
        self.assertIn("Sharing / palette settings...", labels)
        self.assertIn("Review tileset cells...", labels)
        self.assertTrue(editor._tileset_gap_highlight.get())
        editor.destroy()


if __name__ == "__main__":
    unittest.main()
