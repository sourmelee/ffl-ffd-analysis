"""Source-bound map selection, explicit ambiguity and persistent Tk views."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.maps.linking import MapCatalogue, MapRecord, CounterpartIndex, PairChoices, android_preview_map
from ffd.maps.tab import MapTab, MapView
from ffd.data.ffdata import FFData
from ffd.files_io.extract_tab import ExtractTab
from tests.test_tileset_genealogy_map_sources import mobile_source, android_source


def record(platform="mobile", *, chapter="A", group=2, pack=0, mid=7, suffix=""):
    key = (f"mobile/{chapter}/mpk/{pack}/map/{mid}" if platform == "mobile"
           else f"android/mpkh/{group}/pack/{pack}/map/{mid}")
    return MapRecord(key, platform, mid, pack,
        {"w": 2, "h": 2, "name": "Room", "layers": [[(0, 0, 1)] * 4],
         "n_layers": 1, "_key": key}, key + suffix, slot=chapter, group=group)


def pair(mobile, android, **extra):
    return {"mobile": mobile.key, "android": android.key,
            "mobile_sha256": mobile.raw_hash, "android_sha256": android.raw_hash,
            "confirmed": True, **extra}


class CatalogueTests(unittest.TestCase):
    def test_native_mobile_map_id_and_filename_identity_are_preserved(self):
        data = SimpleNamespace(sp_slots={"Prologue": mobile_source()},
                               sp_paths={"Prologue": "Actual.sp"}, obb_files={})
        catalogue = MapCatalogue.collect(data)
        self.assertEqual([r.key for r in catalogue.mobile], ["mobile/Actual/mpk/0/map/7"])
        self.assertEqual(catalogue.mobile[0].slot, "Prologue")
        self.assertEqual(catalogue.mobile[0].parsed["_map_id"], 7)

    def test_sparse_mobile_packs_use_their_actual_number(self):
        files = mobile_source()
        files["mpk2.dat"] = files.pop("mpk0.dat")
        with patch("ffd.maps.linking.parse_pack_directory", return_value={7: (2, 0, len(files["mpk2.dat"]))}):
            c = MapCatalogue.collect(SimpleNamespace(sp_slots={"A": files}, sp_paths={}, obb_files={}))
        self.assertEqual(c.mobile[0].key, "mobile/A/mpk/2/map/7")

    def test_duplicate_android_ids_in_different_story_banks_remain_distinct(self):
        files = android_source()
        files.update({"mpkh8.dat": files["mpkh2.dat"], "mpk8_0.dat": files["mpk2_0.dat"]})
        c = MapCatalogue.collect(SimpleNamespace(sp_slots={}, obb_files=files))
        self.assertEqual([r.key for r in c.android], ["android/mpkh/2/pack/0/map/7", "android/mpkh/8/pack/0/map/7"])

    def test_verified_android_adapter_keeps_absent_layers_and_exact_words(self):
        parsed = android_preview_map(android_source()["mpk2_0.dat"])
        self.assertEqual(parsed["layers"], [[], [(0, 1, 2), (0, 0, 3), (0, 1, 0), (0, 0, 1)],
                                             [(0, 0, 3), (0, 0, 2), (0, 0, 1), (0, 0, 0)]])
        self.assertEqual(parsed["n_layers"], 3)

    def test_inputs_are_not_modified(self):
        files = mobile_source()
        before = deepcopy(files)
        MapCatalogue.collect(SimpleNamespace(sp_slots={"A": files}, sp_paths={}, obb_files={}))
        self.assertEqual(files, before)

    def test_truncated_android_pack_cannot_create_a_navigation_record(self):
        files = android_source()
        files["mpk2_0.dat"] = files["mpk2_0.dat"][:-1]
        self.assertFalse(MapCatalogue.collect(SimpleNamespace(sp_slots={}, obb_files=files)).android)


class CorrespondenceTests(unittest.TestCase):
    def setUp(self):
        self.mobile, self.android, self.other = record(), record("android"), record("android", group=8)
        self.records = {r.key: r for r in (self.mobile, self.android, self.other)}

    def test_numeric_ids_and_dimensions_alone_never_pair_maps(self):
        index = CounterpartIndex(self.records)
        self.assertEqual(index.candidates(self.mobile.key), [])
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_even_unique_automatic_candidate_requires_a_choice(self):
        index = CounterpartIndex(self.records, events={self.mobile.key: "same", self.android.key: "same"})
        self.assertEqual(len(index.candidates(self.mobile.key)), 1)
        self.assertEqual(index.candidates(self.mobile.key)[0].status, "candidate")
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_event_and_layout_candidates_are_combined_without_promoting_either(self):
        index = CounterpartIndex(self.records, events={self.mobile.key: "a", self.android.key: "a"},
            layouts={self.mobile.key: "b", self.android.key: "b", self.other.key: "b"})
        candidates = index.candidates(self.mobile.key)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(len(next(c for c in candidates if c.key == self.android.key).reasons), 2)
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_reviewed_pairs_require_exact_source_hashes(self):
        row = pair(self.mobile, self.android, layers=[[1, 1]])
        index = CounterpartIndex(self.records, reviewed=[row])
        self.assertEqual(index.preferred(self.mobile.key).key, self.android.key)
        self.assertIn("reviewed layer alignment is limited", index.preferred(self.mobile.key).reasons)
        row["android_sha256"] = "old"
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_confirmation_must_be_literal_true(self):
        index = CounterpartIndex(self.records, reviewed=[pair(self.mobile, self.android, confirmed="false")])
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_chosen_pair_overrides_reviewed_navigation_without_changing_review(self):
        row = pair(self.mobile, self.android)
        choices = PairChoices()
        choices.remember(self.mobile, self.other)
        index = CounterpartIndex(self.records, reviewed=[row], choices=choices)
        self.assertEqual(index.preferred(self.mobile.key).key, self.other.key)
        self.assertEqual(row, pair(self.mobile, self.android))

    def test_ambiguous_reverse_saved_pairs_are_not_arbitrarily_selected(self):
        other_mobile = record(chapter="B")
        choices = PairChoices()
        choices.remember(self.mobile, self.android)
        choices.remember(other_mobile, self.android)
        index = CounterpartIndex({**self.records, other_mobile.key: other_mobile}, choices=choices)
        self.assertEqual(len(index.candidates(self.android.key)), 2)
        self.assertIsNone(index.preferred(self.android.key))

    def test_choice_rejects_a_changed_source(self):
        choices = PairChoices()
        choices.remember(self.mobile, self.android)
        self.android.raw_hash = "changed source"
        index = CounterpartIndex(self.records, choices=choices)
        self.assertIsNone(index.preferred(self.mobile.key))

    def test_malformed_saved_pair_is_not_a_counterpart(self):
        choices = PairChoices()
        choices.document["pairs"] = [{"mobile": ["invalid"]}]
        self.assertEqual(CounterpartIndex(self.records, choices=choices).candidates(self.mobile.key), [])


class ChoicePersistenceTests(unittest.TestCase):
    def test_persisted_pair_round_trips_and_unknown_metadata_survives(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pairs.json"
            path.write_text(json.dumps({"version": 1, "pairs": [], "note": "Keep me"}))
            choices = PairChoices(path)
            choices.remember(record(), record("android"), persist=True)
            restored = PairChoices(path)
            self.assertEqual(restored.document["note"], "Keep me")
            self.assertEqual(restored.pairs[0]["kind"], "navigation_choice")
            self.assertNotIn("confirmed", restored.pairs[0])

    def test_session_only_choice_is_not_accidentally_saved_later(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pairs.json"
            choices = PairChoices(path)
            choices.remember(record(chapter="A"), record("android"))
            self.assertFalse(path.exists())
            choices.remember(record(chapter="B"), record("android", group=3), persist=True)
            self.assertEqual([r["mobile"] for r in PairChoices(path).pairs], ["mobile/B/mpk/0/map/7"])
            self.assertEqual(len(choices.pairs), 2)

    def test_corrupt_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pairs.json"
            path.write_text("broken")
            choices = PairChoices(path)
            with self.assertRaises(ValueError):
                choices.remember(record(), record("android"), persist=True)
            self.assertEqual(path.read_text(), "broken")

    def test_same_platform_choice_is_rejected(self):
        with self.assertRaises(ValueError):
            PairChoices().remember(record(), record(chapter="B"))


class MapWidgetTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.root.geometry("1100x720")
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.root.destroy)
        self.mobile, self.android, self.other = record(), record("android"), record("android", group=8)
        self.catalogue = MapCatalogue([self.mobile], [self.android, self.other])

        def render(view, _event=None):
            color = (70, 120, 40, 255) if view.mode == "mobile" else (40, 70, 120, 255)
            view.viewer.show(Image.new("RGBA", (1600, 1000), color))

        self.collect_patch = patch("ffd.maps.linking.MapCatalogue.collect", return_value=self.catalogue)
        self.index_patch = patch("ffd.maps.linking.CounterpartIndex.build", side_effect=lambda c, s, p, o, choices:
            CounterpartIndex(c.records, events={r.key: "same" for r in c.mobile+c.android}, choices=choices))
        self.render_patch = patch.object(MapView, "_render_selected", render)
        for mock in (self.collect_patch, self.index_patch, self.render_patch):
            mock.start()
            self.addCleanup(mock.stop)
        self.tab = MapTab(self.root, FFData(), pairs_path=Path(self.directory.name) / "pairs.json")
        self.tab.pack(fill="both", expand=True)
        deadline = time.monotonic() + 5
        while self.tab.index is None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.root.update()

    def choose(self, mode, key):
        view = self.tab.views[mode]
        self.tab.notebook.select(view)
        self.root.update()
        view.select_key(key, render=True)
        self.tab.map_selected(view)
        self.root.update()
        return view

    def test_three_named_tabs_and_exact_android_selection_link(self):
        self.assertEqual([self.tab.notebook.tab(i, "text") for i in self.tab.notebook.tabs()],
                         ["Android", "Mobile", "Android with Mobile tilesets"])
        self.choose("android", self.other.key)
        self.assertEqual(self.tab.views["android_mobile_ts"].selected_key(), self.other.key)
        self.assertIsNone(self.tab.views["mobile"].selected_key())

    def test_ambiguous_mobile_candidates_do_not_move_android(self):
        self.choose("android", self.other.key)
        self.choose("mobile", self.mobile.key)
        self.assertEqual(self.tab.views["android"].selected_key(), self.other.key)
        self.assertIn("2 possible", self.tab.link_status.cget("text"))

    def test_explicit_pair_links_all_three_and_can_be_reloaded(self):
        self.choose("mobile", self.mobile.key)
        self.tab.link_pair(self.mobile.key, self.android.key, remember=True)
        self.root.update()
        self.assertEqual(self.tab.views["android"].selected_key(), self.android.key)
        self.assertEqual(self.tab.views["android_mobile_ts"].selected_key(), self.android.key)
        self.assertEqual(self.tab.views["mobile"].selected_key(), self.mobile.key)
        self.assertTrue(self.tab.choices.path.exists())

    def test_zoom_pan_and_layers_survive_tab_round_trip(self):
        native = self.choose("android", self.android.key)
        native.viewer.zoom_in()
        native._layer_visible[0].set(False)
        self.root.update()
        native.viewer.canvas.xview_moveto(.25)
        native.viewer.canvas.yview_moveto(.20)
        self.root.update()
        before = (native.viewer._zoom, native.viewer.canvas.xview()[0], native.viewer.canvas.yview()[0])
        self.tab.notebook.select(self.tab.views["android_mobile_ts"])
        self.root.update()
        self.tab.notebook.select(native)
        self.root.update()
        after = (native.viewer._zoom, native.viewer.canvas.xview()[0], native.viewer.canvas.yview()[0])
        self.assertEqual(before[0], after[0])
        self.assertAlmostEqual(before[1], after[1], places=3)
        self.assertAlmostEqual(before[2], after[2], places=3)
        self.assertFalse(native._layer_visible[0].get())

    def test_search_filters_without_losing_displayed_map(self):
        view = self.choose("android", self.android.key)
        view._search_var.set("mpkh8")
        self.root.update()
        self.assertEqual(view.listbox.size(), 1)
        self.assertEqual(view.selected_key(), self.android.key)
        view.select_key(self.android.key)
        self.assertEqual(view._search_var.get(), "")

    def test_link_toggle_keeps_selections_independent(self):
        self.choose("android", self.android.key)
        self.tab.link_selection.set(False)
        self.choose("android_mobile_ts", self.other.key)
        self.assertEqual(self.tab.views["android"].selected_key(), self.android.key)
        self.tab.link_selection.set(True)
        self.tab.map_selected(self.tab.active_view())
        self.assertEqual(self.tab.views["android"].selected_key(), self.other.key)

    def test_data_reload_does_not_select_same_numeric_id_in_another_bank(self):
        view = self.choose("android", self.android.key)
        self.catalogue.android = [self.other]
        self.tab.on_data_change()
        self.root.update()
        self.assertIsNone(view.selected_key())

    def test_dynamic_native_layer_controls_keep_absent_plane_indices(self):
        self.android.parsed["layers"] = [[], [(0, 0, 1)] * 4, [(0, 0, 2)] * 4]
        view = self.choose("android", self.android.key)
        self.assertEqual(len(view._layer_visible), 3)
        self.assertTrue(view._layer_buttons[2].winfo_ismapped())

    def test_candidate_dialog_requires_selection_and_can_link_without_saving(self):
        import tkinter as tk
        from tkinter import ttk
        self.choose("mobile", self.mobile.key)
        self.tab._open_candidates()
        self.root.update()
        dialog = next(w for w in self.tab.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(dialog))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        self.assertEqual(len(tree.get_children()), 2)
        self.assertEqual(tree.selection(), ())
        tree.selection_set(tree.get_children()[1])
        next(w for w in widgets if isinstance(w, ttk.Checkbutton)
             and str(w.cget("text")).startswith("Remember")).invoke()
        next(w for w in widgets if isinstance(w, ttk.Button)
             and w.cget("text") == "Link selected map").invoke()
        self.root.update()
        self.assertEqual(self.tab.views["android"].selected_key(), self.other.key)
        self.assertFalse(self.tab.choices.path.exists())

    def test_optional_analysis_failure_keeps_manual_matching_available(self):
        self.choose("android", self.android.key)
        self.index_patch.stop()
        with patch("ffd.maps.linking.CounterpartIndex.build", side_effect=ValueError("bad optional analysis")):
            self.tab.on_data_change()
            deadline = time.monotonic() + 5
            while self.tab.index is None and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.005)
        self.assertIsNotNone(self.tab.index)
        self.assertIn("bad optional analysis", self.tab.index.warnings)
        self.assertEqual(str(self.tab.match_button.cget("state")), "normal")


class MobileLayerTests(unittest.TestCase):
    def test_mobile_two_layer_visibility_is_honored_without_changing_extraction_default(self):
        sheet = Image.new("RGBA", (256, 256))
        sheet.paste((255, 0, 0, 255), (16, 0, 32, 16))
        sheet.paste((0, 0, 255, 255), (32, 0, 48, 16))
        parsed = {"w": 1, "h": 1, "bpt": 3, "tile_data": ((2 << 12) | 1).to_bytes(3, "big"),
                  "ts0_id": 0, "ts1_id": 255, "pal0": 0, "pal1": 0}
        resolver = SimpleNamespace(get=lambda *_: sheet)
        both = ExtractTab._render_mobile_map(SimpleNamespace(), parsed, resolver=resolver)
        bottom = ExtractTab._render_mobile_map(SimpleNamespace(), parsed, resolver=resolver, visible_layers=[True, False])
        self.assertEqual(both.getpixel((0, 0)), (0, 0, 255, 255))
        self.assertEqual(bottom.getpixel((0, 0)), (255, 0, 0, 255))


if __name__ == "__main__":
    unittest.main()
