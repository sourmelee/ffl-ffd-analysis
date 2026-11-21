"""Regression checks for lazy browsing, bounded caches and view lifecycle."""
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from ffd.services.cache import ByteLRU, GraphicsDiskCache
from ffd.services.graphics import GraphicsCatalog, native_character_sequences, native_character_frame


def picture_pack(color):
    im = Image.new("P",(8,8),1)
    im.putpalette([0,0,0,*color]+[0]*762)
    out = io.BytesIO()
    im.save(out,format="GIF")
    payload = out.getvalue()
    blob = struct.pack(">2I",8,8+len(payload))+payload
    return struct.pack(">2I",8,8+len(blob))+blob


class CacheTests(unittest.TestCase):
    def test_byte_lru_eviction_obeys_recency_and_replacement(self):
        c = ByteLRU(12,4)
        c["a"],c["b"] = b"aaaaaa",b"bbbbbb"
        self.assertEqual(c.get("a"),b"aaaaaa")
        c["c"] = b"cccccc"
        self.assertNotIn("b",c)
        self.assertEqual(c.bytes,12)
        c["a"] = b"x"*100
        self.assertNotIn("a",c)
        self.assertLessEqual(c.bytes,c.max_bytes)
        c.clear()
        self.assertEqual(c.bytes,0)

    def test_disk_cache_is_disposable_bounded_and_preserves_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = GraphicsDiskCache(tmp,max_items=2)
            keep = Path(tmp)/"user_notes.json"
            keep.write_text("keep",encoding="utf-8")
            unrelated_hash = Path(tmp)/("a"*64+".png")
            unrelated_hash.write_bytes(b"unrelated file")
            cache.put_json("a",{"value":1})
            self.assertEqual(cache.get_json("a"),{"value":1})
            cache._path("a",".json").write_text("broken",encoding="utf-8")
            self.assertIsNone(cache.get_json("a"))
            cache.put_image("b",Image.new("RGBA",(2,2),(1,2,3,4)))
            self.assertEqual(cache.get_image("b").getpixel((0,0)),(1,2,3,4))
            cache.put_json("c",{})
            self.assertLessEqual(len(cache.files()),2)
            cache.clear()
            self.assertEqual(keep.read_text(encoding="utf-8"),"keep")
            self.assertEqual(unrelated_hash.read_bytes(),b"unrelated file")


class CatalogTests(unittest.TestCase):
    def test_build_does_not_decode_and_preserves_same_id_chapter_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b = picture_pack((200,10,20)),picture_pack((10,200,20))
            data = SimpleNamespace(sp_slots={"A":{"chpk.dat":a},"B":{"chpk.dat":b}},obb_files={})
            c = GraphicsCatalog(data,GraphicsDiskCache(tmp))
            with patch("ffd.services.graphics.entry_image",side_effect=AssertionError("eager decode")):
                assets = c.build("characters")
            self.assertEqual(len(assets),2)
            keys = list(assets)
            self.assertNotEqual(c.image(keys[0]).tobytes(),c.image(keys[1]).tobytes())
            self.assertEqual({a.source for a in assets.values()},{"A","B"})

    def test_changed_source_invalidates_disk_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = SimpleNamespace(sp_slots={"A":{"chpk.dat":picture_pack((200,10,20))}},obb_files={})
            c = GraphicsCatalog(data,GraphicsDiskCache(tmp))
            key = next(iter(c.build("characters")))
            before = c.thumbnail(key).tobytes()
            data.sp_slots["A"]["chpk.dat"] = picture_pack((10,200,20))
            c.build("characters")
            self.assertNotEqual(before,c.thumbnail(key).tobytes())

    def test_monster_links_use_model_and_palette_not_level(self):
        data = SimpleNamespace(sp_slots={},obb_files={})
        c = GraphicsCatalog(data)
        body = bytearray(64)
        body[0] = 17
        struct.pack_into(">I",body,2,123456)
        struct.pack_into(">I",body,10,1234)
        struct.pack_into(">H",body,56,9)
        body[58] = 2
        record = {"id":88,"name":"Synthetic enemy","body":bytes(body)}
        with patch("ffd.monsters.parser.parse_monsters_mobile",return_value=[record]):
            grouped = c._enemy_models({"boot_data.dat":b"source"})
        self.assertIn((9,2),grouped)
        self.assertNotIn((17,2),grouped)
        self.assertEqual(grouped[(9,2)][0]["gil"],1234)
        self.assertEqual(grouped[(9,2)][0]["max_hp"],123456)
        json.dumps(grouped[(9,2)])

    def test_inp_nearest_flag_is_supported(self):
        from ffd.services.assets import decode_image_bytes
        im = Image.new("RGBA",(2,2),(12,34,56,255))
        buf = io.BytesIO();im.save(buf,format="PNG")
        self.assertEqual(decode_image_bytes(b"INP\x01"+buf.getvalue()).tobytes(),im.tobytes())

    def test_native_loop_transition_and_terminal_key(self):
        from ffd.services.graphics import next_native_character_key
        seq = {"frames":[{}, {}, {}],"loop_from":0,"loop_to":1}
        self.assertEqual(next_native_character_key(seq,1),0)
        seq["loop_from"] = seq["loop_to"] = 0
        self.assertIsNone(next_native_character_key(seq,2))


class GuiTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(str(exc[1]))

    def tearDown(self):
        if hasattr(self,"root"):
            self.root.update_idletasks()
            self.root.destroy()
        self.assertFalse(self.errors)

    def pump(self,condition,timeout=5):
        end = time.monotonic()+timeout
        while not condition() and time.monotonic()<end:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(condition())

    def test_thumbnail_page_and_filter_bound_decoding_without_global_wheel_binding(self):
        from ffd.gui_core.thumb_list import ThumbList
        before = self.root.bind_all("<MouseWheel>")
        calls = []
        def load(i):
            calls.append(i)
            return Image.new("RGBA",(8,8),(i%255,0,0,255))
        thumbs = ThumbList(self.root,on_select=lambda _k:None)
        thumbs.pack()
        thumbs.set_items([(str(i),lambda i=i:load(i),f"asset {i}") for i in range(1000)])
        self.pump(lambda:len(thumbs._photos)==40)
        self.assertEqual(len(calls),40)
        self.assertEqual(len(thumbs.tree.get_children()),40)
        self.assertEqual(self.root.bind_all("<MouseWheel>"),before)
        thumbs.search.set("asset 999")
        self.pump(lambda:len(thumbs._photos)==1)
        self.assertEqual(thumbs.tree.get_children(),("999",))

    def test_hidden_views_coalesce_load_events_and_unsubscribe(self):
        from ffd.data.ffdata import FFData
        from ffd.gui_core.base import TabBase
        class CounterTab(TabBase):
            calls = 0
            def on_data_change(self):
                self.calls += 1
        data = FFData()
        tab = CounterTab(self.root,data)
        tab.set_visible(False)
        for _ in range(6):data._notify()
        self.root.update()
        self.assertEqual(tab.calls,0)
        tab.set_visible(True)
        self.assertEqual(tab.calls,1)
        for _ in range(6):data._notify()
        self.root.update()
        self.assertEqual(tab.calls,2)
        tab.destroy()
        self.assertNotIn(tab.request_refresh,data._listeners)

    def test_large_zoom_allocates_only_viewport_photo(self):
        from ffd.gui_core.image_panel import ImagePanel
        viewer = ImagePanel(self.root)
        viewer.pack()
        viewer.show(Image.new("RGBA",(1024,1024)))
        viewer._zoom = 16
        viewer._render()
        self.assertLess(viewer._photo.width(),1024)
        self.assertLess(viewer._photo.height(),1024)


ROOT = Path(__file__).resolve().parents[2]
SP = ROOT/"Mobile/Scratchpads/ChapterGladiatorHall.sp"


@unittest.skipUnless(SP.is_file(),"Local Mobile data required")
class NativeSequenceTests(unittest.TestCase):
    def test_field_and_job_sequences_use_original_records(self):
        from ffd.containers import parse_sp
        from ffd.mobile.images import entry_image
        from ffd.mobile.anim import render_frame
        files = parse_sp(SP)
        for entry in (13,43):
            sheet = entry_image(files["chpk.dat"],entry)
            sequences = native_character_sequences(files,entry,0,sheet.size)
            self.assertTrue(sequences)
            seq = sequences[0]
            expected = render_frame(seq["native_anim"],{0:sheet},seq["native_index"],0,
                                    origin=seq["native_origin"],size=seq["native_size"])
            self.assertEqual(native_character_frame(seq,sheet,0).tobytes(),expected.tobytes())
            self.assertGreater(seq["frames"][0]["duration"],0)


@unittest.skipUnless(SP.is_file() and (ROOT/"Android/proper_obb").is_dir(),"Local game assets required")
class RetailGuiTests(GuiTests):
    # Only the explicitly defined retail interaction tests are run in this class.
    test_thumbnail_page_and_filter_bound_decoding_without_global_wheel_binding = None
    test_hidden_views_coalesce_load_events_and_unsubscribe = None
    test_large_zoom_allocates_only_viewport_photo = None

    def data(self):
        from ffd.data.ffdata import FFData
        from ffd.containers import parse_sp
        from ffd.ports.android import FolderFiles
        data = FFData()
        data.sp_slots["Postgame"] = parse_sp(SP)
        data.obb_files = FolderFiles(ROOT/"Android/proper_obb")
        data.obb_path = str(ROOT/"Android/proper_obb")
        return data

    def test_gallery_compare_csv_and_contact_sheet(self):
        from ffd.characters.tab import CharacterTab
        tab = CharacterTab(self.root,self.data())
        tab.pack()
        self.root.update_idletasks()
        self.assertIsNotNone(tab._selected)
        tab._pin()
        tab.src.set("android")
        tab.on_data_change()
        self.assertIsNotNone(tab._pinned)
        tab._compare()
        self.assertIn("comparison",tab.viewer._info.cget("text"))
        with tempfile.TemporaryDirectory() as tmp:
            csv = str(Path(tmp)/"catalog.csv")
            image = str(Path(tmp)/"page.png")
            with patch("ffd.gui_core.asset_gallery.filedialog.asksaveasfilename",return_value=csv):
                tab._export_csv()
            with patch("ffd.gui_core.asset_gallery.filedialog.asksaveasfilename",return_value=image):
                tab._export_page()
            self.assertIn("metadata_json",Path(csv).read_text(encoding="utf-8-sig"))
            with Image.open(image) as im:
                self.assertEqual(im.width,800)

    def test_native_animation_export_and_pause_on_hide(self):
        from ffd.animation.tab import AnimationTab
        tab = AnimationTab(self.root,self.data())
        self.root.update_idletasks()
        tab.src_var.set("Mobile")
        tab.on_data_change()
        self.assertEqual(tab.current_entry["kind"],"mobile_native")
        tab._start()
        self.assertTrue(tab.playing)
        tab.set_visible(False)
        self.assertFalse(tab.playing)
        self.assertIsNone(tab._after_id)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp)/"frame.png")
            with patch("ffd.animation.tab.filedialog.asksaveasfilename",return_value=path):
                tab._export_frame()
            with Image.open(path) as im:
                self.assertEqual(im.size,tab.current_entry["native_size"])

    def test_effect_inspector_and_prerender_cancellation(self):
        from ffd.effects.tab import EffectPlayerTab
        tab = EffectPlayerTab(self.root,self.data())
        tab.goto(7,72)
        self.root.update()
        self.assertIsNotNone(tab._last)
        tab.inspector.select(2)
        self.root.update()
        self.assertTrue(tab.ops.get("1.0","end").strip())
        tab._prerender()
        self.assertIsNotNone(tab._pre_job)
        tab.set_visible(False)
        self.assertIsNone(tab._pre_job)
        self.assertLessEqual(tab.sess._cache.bytes,64*1024*1024)


if __name__ == "__main__":
    unittest.main()
