"""Retail-free native Tk coverage for the genealogy workbench.

The report fixtures come from the real analyzer. Native widget tests skip when
Tk/ImageTk or a display is unavailable; navigation still imports headlessly.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.data.ffdata import FFData
from ffd.gui_stub import HAS_GUI, tk
from ffd.tileset_genealogy.analyze import build_report
from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import json_text


def _small_report():
    corpus = Corpus()
    cells = []
    for number in range(1, 6):
        image = Image.new("RGBA", (16, 16), (number * 23, 30, 40, 255))
        image.putpixel((number, 2), (250, number * 17, 10, 255))
        cells.append(image)
    for chapter, ordering in (("Chapter1", [0, 1, 2, 3]),
                              ("Chapter3", [4, 3, 1, 0, 2])):
        image = Image.new("RGBA", (16 * len(ordering), 16))
        for column, index in enumerate(ordering):
            image.paste(cells[index], (column * 16, 0))
        sheet = Sheet(f"mobile/{chapter}/cpk/0/entry/2/palette/0", "mobile",
                      "synthetic", image.width, image.height, 16, 16,
                      chapter=chapter, slot=chapter, pack=0, entry=2, palette=0)
        add_sheet(corpus, sheet, image, keep_image=True)
        corpus.chapters.append({"chapter": chapter, "slot": chapter,
                                "indexed_cpk_entries": 1})
    return build_report(corpus)


class _RunningProcess:
    running = True
    stopped = False
    returncode = None
    elapsed = 0.0

    def stop(self):
        self.stopped = True
        self.running = False
        self.returncode = -1

    def lines(self):
        return []


class TestReviewImagePaths(unittest.TestCase):
    def test_review_index_cannot_escape_selected_directory(self):
        from ffd.tileset_genealogy.tab import review_items

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            selected = base / "selected"
            selected.mkdir()
            outside = base / "outside.png"
            Image.new("RGBA", (1, 1), "red").save(outside)
            for relative in ("../outside.png", str(outside.resolve())):
                with self.subTest(path=relative):
                    (selected / "index.json").write_text(
                        json.dumps([{"file": relative}]), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "inside the selected folder"):
                        review_items(selected)

    def test_review_index_rejects_non_png_and_invalid_records(self):
        from ffd.tileset_genealogy.tab import review_items

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "evidence.json").write_text("{}", encoding="utf-8")
            for value in ({"file": "evidence.json"}, {"file": 3}, "invalid"):
                with self.subTest(record=value):
                    (base / "index.json").write_text(json.dumps([value]), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        review_items(base)


class TestGenealogyNavigation(unittest.TestCase):
    def test_analysis_navigation_registers_the_new_view_once(self):
        from ffd.gui_core.app import FFDApp
        from ffd.tileset_genealogy.tab import TilesetGenealogyTab

        self.assertIn(TilesetGenealogyTab, dict(FFDApp.NAV)["Analysis"])
        self.assertEqual(FFDApp.TAB_ORDER.count(TilesetGenealogyTab), 1)
        self.assertTrue(TilesetGenealogyTab.WANTS_APP)
        self.assertEqual(TilesetGenealogyTab.LABEL, "Tileset Genealogy")


@unittest.skipUnless(HAS_GUI, "needs Tk and Pillow ImageTk")
class TestGenealogyNativeTk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
        except Exception as error:
            raise unittest.SkipTest(f"needs a Tk display: {error}") from error

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from ffd.tileset_genealogy.tab import TilesetGenealogyTab

        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.data = FFData()
        self.app = SimpleNamespace(data=self.data)
        self.tab = TilesetGenealogyTab(self.root, self.app)
        self.tab.pack(fill="both", expand=True)
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.dialogs = patch("ffd.tileset_genealogy.tab.messagebox")
        self.messagebox = self.dialogs.start()
        self.addCleanup(self.dialogs.stop)

    def tearDown(self):
        if self.tab.winfo_exists():
            self.tab.destroy()
        self.root.update()
        self.temp.cleanup()
        self.assertEqual(self.errors, [], "Tk callbacks failed")

    def pump(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Tk operation did not complete")

    def save_report(self, name="synthetic.json"):
        path = self.directory / name
        path.write_text(json_text(_small_report()), encoding="utf-8")
        return path

    def load_report(self):
        path = self.save_report()
        self.tab._load_report(path)
        self.pump(lambda: self.tab.document is not None)
        return path

    def test_real_report_loads_off_thread_with_full_provenance(self):
        from ffd.tileset_genealogy.gui_model import ReportDocument

        path = self.save_report()
        load = ReportDocument.load
        threads = []

        def record_thread(source):
            threads.append(threading.get_ident())
            return load(source)

        with patch.object(ReportDocument, "load", side_effect=record_thread):
            self.tab._load_report(path)
            self.pump(lambda: self.tab.document is not None)

        self.assertTrue(threads)
        self.assertNotEqual(threads[0], threading.get_ident())
        document = self.tab.document
        self.assertEqual(document.report, _small_report())
        self.assertIn("historical descent is not established",
                      self.tab.summary_text.get("1.0", "end").casefold())
        self.assertIn("Inventory", document.sections)
        self.assertIn("Sheet relations", document.sections)
        self.assertIn("Policy and provenance", document.sections)
        self.assertEqual(Path(self.tab._document_path), path)

    def test_filter_and_selection_reveal_complete_original_evidence(self):
        self.load_report()
        self.tab.section_var.set("Inventory")
        self.tab._show_rows()
        self.pump(lambda: len(self.tab.tree.get_children()) == 2)

        self.tab.filter_var.set("Chapter3")
        self.pump(lambda: len(self.tab.tree.get_children()) == 1)
        item = self.tab.tree.get_children()[0]
        self.tab.tree.selection_set(item)
        self.tab.tree.event_generate("<<TreeviewSelect>>")
        self.pump(lambda: "Chapter3" in self.tab.detail_text.get("1.0", "end"))
        detail = json.loads(self.tab.detail_text.get("1.0", "end").split("\n\n", 1)[1])
        original = self.tab.document.sections["Inventory"][1]
        self.assertEqual(detail, original)
        self.assertEqual(detail["chapter"], "Chapter3")
        self.assertEqual(detail["pack"], 0)
        self.assertEqual(detail["entry"], 2)
        self.assertEqual(detail["palette"], 0)

        self.tab.filter_var.set("no such chapter exists")
        self.pump(lambda: not self.tab.tree.get_children())
        self.assertEqual(len(self.tab.document.sections["Inventory"]), 2)

    def test_malformed_report_is_reported_and_existing_report_survives(self):
        self.load_report()
        document = self.tab.document
        bad = self.directory / "bad.json"
        bad.write_text("{broken JSON", encoding="utf-8")
        self.tab._load_report(bad)
        self.pump(lambda: self.messagebox.showerror.called)
        self.assertIs(self.tab.document, document)
        self.assertEqual(bad.read_text(encoding="utf-8"), "{broken JSON")

    def test_mode_specific_controls_are_visible_only_when_relevant(self):
        from ffd.tileset_genealogy.gui_model import MODES

        for mode, label in MODES:
            with self.subTest(mode=mode):
                self.tab.mode_var.set(label)
                self.tab._mode_changed()
                self.assertEqual(bool(self.tab.fuzzy_row.winfo_manager()),
                                 mode == "assess-context")
                self.assertEqual(bool(self.tab.map_row.winfo_manager()),
                                 mode in ("map-context", "assess-context"))
                self.assertEqual(bool(self.tab.chapter_row.winfo_manager()),
                                 mode == "leave-one-out")
                self.assertEqual(bool(self.tab.mobile_only_check.winfo_manager()),
                                 mode in ("leave-one-out", "fuzzy"))
                self.assertEqual(bool(self.tab.exact_only_check.winfo_manager()),
                                 mode in ("inventory", "analyze"))
                self.assertEqual(bool(self.tab.review_row.winfo_manager()),
                                 mode != "leave-one-out")

    def test_loaded_project_request_captures_original_paths_and_slots(self):
        scratchpad = self.directory / "Mobile chapter with spaces.sp"
        scratchpad.write_bytes(b"source identity only")
        android = self.directory / "Android folder"
        android.mkdir()
        self.data.sp_slots["Chapter1"] = {}
        self.data.sp_paths["Chapter1"] = str(scratchpad)
        self.data.obb_files = {}
        self.data.obb_path = str(android)
        self.tab.source_var.set("Loaded project")
        request = self.tab._request()
        self.assertEqual(request.scratchpads, (("Chapter1", str(scratchpad)),))
        self.assertEqual(request.android, str(android))
        self.assertEqual(request.sp_dir, "")

        self.data.sp_paths["Chapter1"] = "changed after snapshot.sp"
        self.assertEqual(request.scratchpads, (("Chapter1", str(scratchpad)),))

    def test_chosen_files_request_does_not_include_loaded_project_sources(self):
        scratchpads = self.directory / "Scratchpads"
        scratchpads.mkdir()
        self.data.sp_slots["Chapter1"] = {}
        self.data.sp_paths["Chapter1"] = "unrelated loaded project.sp"
        self.tab.source_var.set("Choose files")
        self.tab.sp_dir.set(str(scratchpads))
        self.tab.android.set("")
        self.tab.output.set(str(self.directory / "reports"))
        request = self.tab._request()
        self.assertEqual(request.sp_dir, str(scratchpads))
        self.assertEqual(request.scratchpads, ())
        self.assertEqual(request.android, "")

    def install_running_process(self):
        process = _RunningProcess()

        def start(command, **options):
            self.started_command = command
            self.tab.driver.proc = process
            self.tab.driver.on_done = options.get("on_done")
            if self.tab.driver.on_state:
                self.tab.driver.on_state(True)
            return True

        self.start_process = patch.object(self.tab.driver, "start", side_effect=start)
        self.start_mock = self.start_process.start()
        self.addCleanup(self.start_process.stop)
        return process

    def prepare_chosen_run(self):
        sources = self.directory / "Scratchpads"
        sources.mkdir()
        (sources / "Chapter1.sp").write_bytes(b"synthetic planning source")
        self.tab.source_var.set("Choose files")
        self.tab.sp_dir.set(str(sources))
        self.tab.android.set("")
        self.tab.output.set(str(self.directory / "reports"))
        self.tab.review_var.set(False)

    def test_run_uses_existing_background_driver_and_stop_cancels(self):
        self.prepare_chosen_run()
        process = self.install_running_process()
        self.tab._run()
        self.start_mock.assert_called_once()
        command = self.started_command
        self.assertIsInstance(command, list)
        self.assertIn("-u", command)
        self.assertIn("--sp-dir", command)
        self.assertIn("--out", command)
        self.assertEqual(command[command.index("--sp-dir") + 1], self.tab.sp_dir.get())
        self.assertTrue(process.running)
        self.tab._stop()
        self.assertTrue(process.stopped)

    def test_project_source_change_cancels_active_run(self):
        scratchpad = self.directory / "Chapter1.sp"
        scratchpad.write_bytes(b"synthetic planning source")
        self.data.sp_slots["Chapter1"] = {"boot_data.dat": b"synthetic"}
        self.data.sp_paths["Chapter1"] = str(scratchpad)
        self.tab.source_var.set("Loaded project")
        self.tab.output.set(str(self.directory / "reports"))
        process = self.install_running_process()
        self.tab._run()
        self.start_mock.assert_called_once()
        self.tab.on_data_change()
        self.assertFalse(process.stopped)

        self.data.sp_paths["Chapter1"] = str(self.directory / "replacement.sp")
        self.tab.on_data_change()
        self.assertTrue(process.stopped)

    def test_destroy_stops_running_process_and_removes_listener(self):
        self.prepare_chosen_run()
        process = self.install_running_process()
        self.tab._run()
        self.start_mock.assert_called_once()
        self.assertIn(self.tab.request_refresh, self.data._listeners)
        self.tab.destroy()
        self.assertTrue(process.stopped)
        self.assertNotIn(self.tab.request_refresh, self.data._listeners)
        self.assertIsNone(self.tab.driver.on_done)
        self.data._notify()
        self.root.update()

    def test_destroy_during_background_load_does_not_call_dead_widgets(self):
        from ffd.tileset_genealogy.gui_model import ReportDocument

        path = self.save_report()
        load = ReportDocument.load
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def blocked_load(source):
            started.set()
            try:
                release.wait(5)
                return load(source)
            finally:
                finished.set()

        with patch.object(ReportDocument, "load", side_effect=blocked_load):
            try:
                self.tab._load_report(path)
                self.pump(started.is_set)
                scheduled = set(self.root.tk.call("after", "info"))
                self.assertTrue(scheduled)
                self.tab.destroy()
                self.assertTrue(scheduled.isdisjoint(self.root.tk.call("after", "info")))
            finally:
                release.set()
            self.pump(finished.is_set)
            self.root.update()
        self.assertEqual(self.errors, [])

    def test_generated_review_png_displays_in_native_image_panel(self):
        reviews = self.directory / "review"
        reviews.mkdir()
        image = reviews / "family-preview.png"
        Image.new("RGBA", (32, 16), (22, 44, 66, 255)).save(image)
        (reviews / "index.json").write_text(json.dumps([
            {"file": image.name, "kind": "whole_sheet_review", "family": "synthetic-family"}
        ]), encoding="utf-8")

        self.tab._load_reviews(reviews)
        self.pump(lambda: self.tab.image_panel._img is not None)
        self.assertEqual(len(self.tab.review_tree.get_children()), 1)
        self.assertEqual(self.tab.image_panel._img.size, (32, 16))
        self.assertEqual(self.tab.image_panel._img.getpixel((0, 0)), (22, 44, 66, 255))
        self.assertEqual(self.tab.image_panel._info.cget("text"), "whole_sheet_review")
        self.assertIsNotNone(self.tab.image_panel._photo)

    def test_invalid_review_image_reports_error_without_tk_callback_failure(self):
        reviews = self.directory / "review"
        reviews.mkdir()
        (reviews / "broken.png").write_bytes(b"not a PNG")
        self.tab._load_reviews(reviews)
        self.pump(lambda: self.messagebox.showerror.called)
        self.assertIsNone(self.tab.image_panel._img)

    def test_successful_background_run_opens_its_generated_report(self):
        self.prepare_chosen_run()
        process = self.install_running_process()
        self.tab._run()
        self.start_mock.assert_called_once()
        plan = self.tab._plan
        plan.report_path.write_text(json_text(_small_report()), encoding="utf-8")
        process.running = False
        process.returncode = 0
        self.tab.driver.on_state(False)
        self.tab.driver.on_done(0)
        self.pump(lambda: self.tab.document is not None)
        self.assertEqual(self.tab._document_path, plan.report_path)
        self.assertEqual(self.tab.document.report, _small_report())
        self.assertEqual(self.tab.notebook.select(), str(self.tab.browse_page))

    def test_failed_run_keeps_report_and_opens_log(self):
        self.load_report()
        document = self.tab.document
        self.tab._run_done(1)
        self.assertIs(self.tab.document, document)
        self.assertEqual(self.tab.notebook.select(), str(self.tab.log_page))
        self.assertIn("failed", self.tab.status_var.get().casefold())

    def test_subset_relation_keeps_reordered_cell_coordinates_visible(self):
        self.load_report()
        self.tab.section_var.set("Sheet relations")
        self.tab._show_rows()
        self.pump(lambda: len(self.tab._rows_cache) == 1
                  and self.tab._rows_cache[0].detail.get("relation") == "subset")
        self.tab.tree.selection_set(self.tab.tree.get_children()[0])
        self.tab.tree.event_generate("<<TreeviewSelect>>")
        self.pump(lambda: '"matches"' in self.tab.detail_text.get("1.0", "end"))
        text = self.tab.detail_text.get("1.0", "end")
        detail = json.loads(text.split("\n\n", 1)[1])
        self.assertEqual(detail["relation"], "subset")
        self.assertEqual(detail["reordered_unambiguous_pairs"], 4)
        self.assertEqual(detail["historical_descent"], "not_established")
        self.assertIn("HIGH", text)
        self.assertTrue(all(match["reordered"] for match in detail["matches"]))

    def test_large_report_is_paginated_without_discarding_records(self):
        corpus = Corpus()
        image = Image.new("RGBA", (16, 16), "green")
        image.putpixel((1, 1), (20, 30, 40, 255))
        for entry in range(self.tab.PAGE_SIZE + 1):
            sheet = Sheet(f"mobile/Chapter1/cpk/0/entry/{entry}/palette/0",
                          "mobile", "synthetic", 16, 16, 16, 16,
                          chapter="Chapter1", pack=0, entry=entry, palette=0)
            add_sheet(corpus, sheet, image)
        path = self.directory / "paginated.json"
        path.write_text(json_text(build_report(corpus)), encoding="utf-8")
        self.tab._load_report(path)
        self.pump(lambda: self.tab.document is not None)
        self.tab.section_var.set("Inventory")
        self.tab._show_rows()
        self.pump(lambda: len(self.tab._rows_cache) == self.tab.PAGE_SIZE + 1
                  and self.tab._rows_cache[0].detail.get("platform") == "mobile")
        self.assertEqual(len(self.tab.tree.get_children()), self.tab.PAGE_SIZE)
        self.tab._change_page(1)
        self.assertEqual(len(self.tab.tree.get_children()), 1)
        self.assertIn("251–251 of 251", self.tab.pages_var.get())
        self.assertEqual(len(self.tab.document.sections["Inventory"]), 251)
        self.tab._change_page(-1)
        self.assertEqual(len(self.tab.tree.get_children()), self.tab.PAGE_SIZE)

    def test_find_linked_occurrence_id_opens_its_evidence(self):
        self.load_report()
        occurrence = self.tab.document.report["tile_occurrences"][0]
        self.tab.reference_var.set(occurrence["id"])
        self.tab._find_reference()
        self.pump(lambda: self.tab.section_var.get() == "Tile occurrences"
                  and '"sheet_id"' in self.tab.detail_text.get("1.0", "end"))
        self.assertEqual(len(self.tab.tree.get_children()), 1)
        text = self.tab.detail_text.get("1.0", "end")
        detail = json.loads(text.split("\n\n", 1)[1])
        self.assertEqual(detail, occurrence)
        self.assertIn("mobile/Chapter1/cpk/0/entry/2/palette/0", detail["sheet_id"])

    def test_older_slow_report_load_cannot_replace_newer_report(self):
        from ffd.tileset_genealogy.gui_model import ReportDocument

        old = self.save_report("old.json")
        new = self.save_report("new.json")
        load = ReportDocument.load
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def slow_old(source):
            if Path(source) == old:
                started.set()
                try:
                    release.wait(5)
                    return load(source)
                finally:
                    finished.set()
            return load(source)

        with patch.object(ReportDocument, "load", side_effect=slow_old):
            try:
                self.tab._load_report(old)
                self.pump(started.is_set)
                self.tab._load_report(new)
                self.pump(lambda: self.tab.document is not None
                          and self.tab._document_path == new)
            finally:
                release.set()
            self.pump(lambda: finished.is_set() and not self.tab._after_ids)
        self.assertEqual(self.tab._document_path, new)
        self.assertEqual(self.tab.document.path, new)

    def test_older_slow_section_query_cannot_replace_current_section(self):
        self.load_report()
        document = self.tab.document
        rows = document.rows
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def slow_inventory(section, query=""):
            if section == "Inventory":
                started.set()
                try:
                    release.wait(5)
                    return rows(section, query)
                finally:
                    finished.set()
            return rows(section, query)

        with patch.object(document, "rows", side_effect=slow_inventory):
            try:
                self.tab.section_var.set("Inventory")
                self.tab._show_rows()
                self.pump(started.is_set)
                self.tab.section_var.set("Sheet relations")
                self.tab._show_rows()
                self.pump(lambda: len(self.tab._rows_cache) == 1
                          and self.tab._rows_cache[0].detail.get("relation") == "subset")
            finally:
                release.set()
            self.pump(lambda: finished.is_set() and not self.tab._after_ids)
        self.assertEqual(self.tab.section_var.get(), "Sheet relations")
        self.assertEqual(self.tab._rows_cache[0].detail["relation"], "subset")

    def test_detail_completion_from_old_report_cannot_overwrite_new_report(self):
        from ffd.tileset_genealogy.gui_model import ReportDocument

        self.load_report()
        self.tab.section_var.set("Inventory")
        self.tab._show_rows()
        self.pump(lambda: len(self.tab.tree.get_children()) == 2)
        self.tab.tree.selection_set("0")
        pending = []
        with patch.object(self.tab, "_background",
                          side_effect=lambda work, done: pending.append((work, done))):
            self.tab._select_row()
            detail_work, detail_done = pending[0]
            old_detail = detail_work()
            replacement = ReportDocument(_small_report())
            self.tab._document_ready(replacement, None)
            expected = self.tab.detail_text.get("1.0", "end")
            detail_done(old_detail, None)
            self.assertEqual(self.tab.detail_text.get("1.0", "end"), expected)
            self.assertIs(self.tab.document, replacement)

    def test_reference_completion_from_old_report_cannot_change_new_report(self):
        from ffd.tileset_genealogy.gui_model import ReportDocument

        self.load_report()
        self.pump(lambda: not self.tab._after_ids)
        occurrence = self.tab.document.report["tile_occurrences"][0]
        self.tab.reference_var.set(occurrence["id"])
        pending = []
        with patch.object(self.tab, "_background",
                          side_effect=lambda work, done: pending.append((work, done))):
            self.tab._find_reference()
            reference_work, reference_done = pending[0]
            found = reference_work()
            self.assertTrue(found)
            replacement = ReportDocument(_small_report())
            self.tab._document_ready(replacement, None)
            expected = self.tab.section_var.get()
            reference_done(found, None)
            self.assertIs(self.tab.document, replacement)
            self.assertEqual(self.tab.section_var.get(), expected)

    def test_reference_completion_cannot_override_new_filter(self):
        self.load_report()
        self.pump(lambda: not self.tab._after_ids)
        occurrence = self.tab.document.report["tile_occurrences"][0]
        self.tab.reference_var.set(occurrence["id"])
        original_section = self.tab.section_var.get()
        pending = []
        with patch.object(self.tab, "_background",
                          side_effect=lambda work, done: pending.append((work, done))):
            self.tab._find_reference()
            reference_work, reference_done = pending[0]
            found = reference_work()
            self.tab.filter_var.set("Chapter3")
            reference_done(found, None)
            self.assertEqual(self.tab.filter_var.get(), "Chapter3")
            self.assertEqual(self.tab.section_var.get(), original_section)


if __name__ == "__main__":
    unittest.main()
