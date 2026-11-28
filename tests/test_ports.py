"""Tests for the Mobile picture / animation decoders (``ffd.mobile.images``, ``ffd.mobile.anim``)
and the ports pipeline (``ffd.ports``).

Synthetic tests always run.  The retail tier needs the user's scratchpads
(``Mobile/Scratchpads``) and raw OBB folder (``Android/raw_obb`` or ``$FFD_RAW_OBB``); the
JVM tier additionally needs ``FFL_JVM_TESTS=1``, Java and the jar."""
import io
import os
import struct
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

from PIL import Image  # noqa: E402

from ffd.mobile import anim as A  # noqa: E402
from ffd.mobile import images as MI  # noqa: E402
from ffd.ports import convert as C  # noqa: E402
from ffd.ports import android as AN  # noqa: E402
from ffd.ports import build as B  # noqa: E402
from ffd.ports.model import PortItem, PortSet, load_portset, save_portset, target_stem, effective_options  # noqa: E402
from ffd.ports.sources import MobileSources  # noqa: E402

SP_DIR = os.path.join(PROJECT, "Mobile", "Scratchpads")
RAW = os.environ.get("FFD_RAW_OBB") or os.path.join(PROJECT, "Android", "raw_obb")


def s16(v):
    return struct.pack(">h", v)


def anim_blob():
    """One image slot (id 5), two sprites, one two-frame looping animation."""
    img = bytes([1, 1]) + s16(5)
    spr = bytes([2, 0, 0, 4, 4, 4, 0, 4, 2])
    f0 = bytes([2, 2,
                0xC0, 0, 1, 2,                 # sprite 0, x s8 = 1, y s8 = 2
                0x2C, 1, 1, 0, 1])             # sprite 1, x = 1 << 3, y = 0 << 3, attr 1 (mirror x)
    f1 = bytes([1, 1, 0x01]) + s16(3) + s16(4) + bytes([2, 2, 9, 8, 7])   # filled 2x2 rect
    seq = bytes([2, 0, 1]) + s16(7) + s16(7 + len(f0)) + f0 + f1
    anm = bytes([1]) + s16(3) + seq
    head_len = 6
    o_img = head_len
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return s16(o_img) + s16(o_spr) + s16(o_anm) + img + spr + anm


class TestAnim(unittest.TestCase):
    def test_parse(self):
        an = A.parse_anim(anim_blob())
        self.assertEqual(an.images, [5])
        self.assertEqual(an.sprites, [(0, 0, 4, 4, 0), (4, 0, 4, 2, 0)])
        seq = an.anims[0]
        self.assertEqual((seq.loop_from, seq.loop_to, len(seq.frames)), (0, 1, 2))
        p0, p1 = seq.frames[0].parts
        self.assertEqual((p0.sprite, p0.x, p0.y, p0.attr), (0, 1, 2, 0))
        self.assertEqual((p1.sprite, p1.x, p1.y, p1.attr), (1, 8, 0, 1))
        r = seq.frames[1].parts[0]
        self.assertEqual((r.kind, r.x, r.y, r.w, r.h, r.rgb), (1, 3, 4, 2, 2, (9, 8, 7)))

    def test_clock(self):
        seq = A.parse_anim(anim_blob()).anims[0]
        # method_840: duration << 4 against a speed of 16 per tick; loop_to 1 jumps back to 0
        self.assertEqual([A.frame_at(seq, t) for t in range(1, 7)], [0, 0, 1, 0, 0, 1])

    def test_render(self):
        an = A.parse_anim(anim_blob())
        src = Image.new("RGBA", (8, 4))
        for x in range(8):
            for y in range(4):
                src.putpixel((x, y), (x * 20, y * 40, 100, 255))
        out = A.render_frame(an, {0: src}, 0, 0, size=(20, 10))
        self.assertEqual(out.getpixel((1, 2)), src.getpixel((0, 0)))
        self.assertEqual(out.getpixel((4, 5)), src.getpixel((3, 3)))
        # sprite 1 = source (4..8, 0..2) mirrored, drawn at (8, 0)
        self.assertEqual(out.getpixel((8, 0)), src.getpixel((7, 0)))
        self.assertEqual(out.getpixel((11, 1)), src.getpixel((4, 1)))
        fr1 = A.render_frame(an, {0: src}, 0, 1, size=(20, 10))
        self.assertEqual(fr1.getpixel((3, 4)), (9, 8, 7, 255))
        self.assertEqual(A.bounds(an, 0, 0), (1, 0, 12, 6))

    def test_transforms_follow_the_quad_corners(self):
        # method_842: attr 4 = 90 deg counter-clockwise, 5 = clockwise, 6 = transpose, 7 = anti-transpose
        src = Image.new("RGBA", (3, 2))
        for x in range(3):
            for y in range(2):
                src.putpixel((x, y), (x, y, 0, 255))
        w, h = 3, 2
        for attr, f in ((4, lambda i, j: (w - 1 - j, i)), (5, lambda i, j: (j, h - 1 - i)),
                        (6, lambda i, j: (j, i)), (7, lambda i, j: (w - 1 - j, h - 1 - i))):
            t = A.transform(src, attr)
            self.assertEqual(t.size, (h, w))
            for i in range(h):
                for j in range(w):
                    u, v = f(i, j)
                    self.assertEqual(t.getpixel((i, j))[:2], (u, v), (attr, i, j))
        self.assertEqual(A.DOJA_FLIP, (0, 1, 2, 3, 4, 6, 7, 5))


def gif_bytes():
    im = Image.new("P", (4, 2), 0)
    pal = [255, 0, 255, 10, 20, 30, 200, 100, 50, 1, 2, 3]
    im.putpalette(pal + [0] * (768 - len(pal)))
    for x in range(4):
        im.putpixel((x, 0), 1)
        im.putpixel((x, 1), 2 if x else 0)
    bio = io.BytesIO()
    im.save(bio, format="GIF")
    return bio.getvalue()


def pack_of(entries):
    """A Mobile picture pack: BE offsets (entries + end) over entry blobs."""
    head = 4 * (len(entries) + 1)
    offs, pos = [], head
    for e in entries:
        offs.append(pos)
        pos += len(e)
    offs.append(pos)
    return b"".join(struct.pack(">I", o) for o in offs) + b"".join(entries)


def entry_of(picture, *palettes):
    subs = [picture] + list(palettes)
    head = 4 * (len(subs) + 1)
    offs, pos = [], head
    for s in subs:
        offs.append(pos)
        pos += len(s)
    offs.append(pos)
    return b"".join(struct.pack(">I", o) for o in offs) + b"".join(subs)


def gif_pack():
    g = gif_bytes()
    ncol = len(Image.open(io.BytesIO(g)).getpalette()) // 3
    alt = bytes([255, 0, 255, 90, 91, 92, 93, 94, 95]) + bytes(3 * (ncol - 3))
    return pack_of([entry_of(g, alt), b""])


class TestImages(unittest.TestCase):
    def test_gif_entry_and_palette(self):
        pk = gif_pack()
        self.assertEqual(MI.entry_count(pk), 2)
        self.assertEqual(list(MI.iter_entries(pk)), [(0, 2, "gif")])
        a = MI.entry_image(pk, 0, 0)
        self.assertEqual(a.getpixel((1, 0)), (10, 20, 30, 255))
        self.assertEqual(a.getpixel((0, 1))[3], 0)                  # index 0 is transparent
        b = MI.entry_image(pk, 0, 1)
        self.assertEqual(b.getpixel((1, 0)), (90, 91, 92, 255))
        self.assertEqual(b.getpixel((1, 1)), (93, 94, 95, 255))
        self.assertIsNone(MI.entry_image(pk, 1, 0))                 # empty entry: not in this chapter
        self.assertIsNone(MI.entry_image(pk, 5, 0))

    def test_bip_groups(self):
        g = [pack_of([b"a"]), pack_of([b"bb"]), pack_of([b"ccc"])]
        head = 16
        offs = [head, head + len(g[0]), head + len(g[0]) + len(g[1])]
        bip = b"".join(struct.pack(">I", o) for o in offs) + struct.pack(">I", offs[2] + len(g[2])) + b"".join(g)
        self.assertEqual(MI.bip_groups(bip), g)


class TestPlacement(unittest.TestCase):
    def pic(self):
        im = Image.new("RGBA", (3, 2), (0, 0, 0, 0))
        im.putpixel((0, 0), (255, 0, 0, 255))
        im.putpixel((1, 1), (0, 255, 0, 255))
        return im

    def test_scale_and_pow2(self):
        can, pos, logical = C.place(self.pic(), {"scale": 2, "canvas": "pow2"})
        self.assertEqual((can.size, pos, logical), ((8, 4), (0, 0), (4, 4)))
        self.assertEqual(can.getpixel((1, 1)), (255, 0, 0, 255))
        self.assertEqual(can.getpixel((3, 3)), (0, 255, 0, 255))
        with self.assertRaises(ValueError):
            C.scale_nn(self.pic(), 0)

    def test_align_offset_and_clip(self):
        can, pos, _ = C.place(self.pic(), {"scale": 1, "canvas": "custom", "canvas_size": [7, 4],
                                           "h_align": "center", "v_align": "bottom", "offset": [1, -1]})
        self.assertEqual(pos, (3, 1))
        self.assertEqual(can.getpixel((3, 1)), (255, 0, 0, 255))
        can, pos, _ = C.place(self.pic(), {"scale": 1, "canvas": "custom", "canvas_size": [2, 2], "offset": [-1, 0]})
        self.assertEqual(can.getpixel((0, 1)), (0, 255, 0, 255))

    def test_crop_content(self):
        im = Image.new("RGBA", (6, 6), (0, 0, 0, 0))
        im.putpixel((3, 4), (1, 2, 3, 255))
        can, _pos, logical = C.place(im, {"scale": 1, "crop": "content"})
        self.assertEqual((can.size, logical), ((1, 1), (1, 1)))

    def test_fills_copy_whole_pixels(self):
        src = Image.new("RGBA", (2, 1))
        src.putpixel((0, 0), (1, 1, 1, 255))
        src.putpixel((1, 0), (2, 2, 2, 255))
        row = lambda c: [c.getpixel((x, 0))[0] for x in range(c.width)]    # noqa: E731
        opts = {"scale": 1, "canvas": "custom", "canvas_size": [6, 1], "offset": [2, 0]}
        self.assertEqual(row(C.place(src, dict(opts, fill="wrap"))[0]), [1, 2, 1, 2, 1, 2])
        self.assertEqual(row(C.place(src, dict(opts, fill="edge"))[0]), [1, 1, 1, 2, 2, 2])
        self.assertEqual(row(C.place(src, dict(opts, fill="mirror"))[0]), [2, 1, 1, 2, 2, 1])
        c = C.place(src, dict(opts, fill="color", fill_color=[9, 9, 9, 255]))[0]
        self.assertEqual(row(c), [9, 9, 1, 2, 9, 9])


class TestEncoding(unittest.TestCase):
    def img(self):
        im = Image.new("RGBA", (8, 4), (0, 0, 0, 0))
        for x in range(5):
            im.putpixel((x, 1), (200, 10, 10, 255))
            im.putpixel((x, 2), (10, 200, 10, 255))
        im.putpixel((7, 3), (5, 6, 7, 0))                     # transparent, odd RGB
        return im

    def test_icp_round_trip_both_decoders(self):
        raw, cont, notes = C.encode(self.img(), "ICP", 1, (5, 3))
        self.assertEqual((cont, notes), ("ICP", []))
        m = AN.container_meta(raw)
        self.assertEqual((m["container"], m["filter"], m["logical"], m["size"]), ("ICP", 1, (5, 3), (8, 4)))
        clean = C._clean_transparent(self.img())
        self.assertIsNone(_diff(AN.decode_container(raw), clean))
        eng, logical, nearest = AN.decode_icp_engine(raw)
        self.assertIsNone(_diff(eng, clean))
        self.assertEqual((logical, nearest), ((5, 3), True))
        first = Image.open(io.BytesIO(raw[12:])).convert("RGBA").getpixel((0, 0))
        self.assertEqual(first, (2, 1, 0, 255))              # the channel marker every retail ICP has

    def test_inp_png_and_fallback(self):
        raw, cont, _ = C.encode(self.img(), "INP", 1, (8, 4))
        self.assertEqual((raw[:4], cont), (b"INP\x01", "INP"))
        self.assertIsNone(_diff(AN.decode_container(raw), C._clean_transparent(self.img())))
        raw, cont, _ = C.encode(self.img(), "PNG", 0, (8, 4))
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        many = Image.new("RGBA", (32, 16))
        for i in range(512):
            many.putpixel((i % 32, i // 32), (i % 256, i // 256, 7, 255))
        raw, cont, notes = C.encode(many, "ICP", 0, (32, 16))
        self.assertEqual(cont, "INP")
        self.assertTrue(notes)


def _diff(a, b):
    from PIL import ImageChops
    return ImageChops.difference(a.convert("RGBA"), b.convert("RGBA")).getbbox()


class TestModel(unittest.TestCase):
    def test_json_round_trip_and_checks(self):
        ps = PortSet(name="t", items=[
            PortItem("monster", {"slot": "S", "pack": "ene.dat", "entry": 3, "palette": 1}, {"id": 3, "variant": 1}),
            PortItem("monster", {"slot": "S", "pack": "ene.dat", "entry": 4}, {"id": 3, "variant": 1}),
            PortItem("picture", {"slot": "S", "pack": "img_etc.dat", "entry": 1}, {"mode": "replace"}),
            PortItem("battle_bg", {"slot": "S", "entry": 2}, {"mode": "add", "variant": 0})])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ps.json")
            save_portset(ps, p)
            back = load_portset(p)
        self.assertEqual(back.to_json(), ps.to_json())
        probs = ps.problems()
        self.assertTrue(any("same target mon3_1" in x for x in probs))
        self.assertTrue(any("target.stem" in x for x in probs))
        self.assertEqual(target_stem(ps.items[0]), "mon3_1")
        self.assertIsNone(target_stem(ps.items[3]))
        o = effective_options(ps.items[0])
        self.assertEqual((o["scale"], o["container"], o["filter"]), (2, "ICP", 1))
        with self.assertRaises(ValueError):
            PortSet.from_json({"format": "something else"})


def boot_with_monsters(models):
    """boot_data with a §9 table (TOC at 0x24, little-endian): models = [(model, variant) | None]."""
    sec = bytearray(struct.pack(">H", len(models)))
    for i, m in enumerate(models):
        if m is None:
            sec.append(0xFF)
            continue
        name = f"M{i}".encode()
        body = bytearray(64)
        body[56], body[57], body[58] = m[0] >> 8, m[0] & 255, m[1]
        sec += bytes([len(name)]) + name + body
    start = 0x40
    boot = bytearray(start)
    struct.pack_into("<II", boot, 0x24, start, start + len(sec))
    return bytes(boot + sec)


class TestPortSession(unittest.TestCase):
    def test_open_resolves_saved_source_alias_without_reparsing(self):
        from ffd.ports.session import PortSession

        path = os.path.join(SP_DIR, "Chapter3.sp")
        files = {"cpk.dat": b"source"}
        data = SimpleNamespace(sp_slots={"Chapter 3": files}, sp_paths={"Chapter 3": path})
        session = PortSession(data)
        saved = PortSet(sources={"Chapter3": path})
        with tempfile.TemporaryDirectory() as folder:
            filename = os.path.join(folder, "set.json")
            save_portset(saved, filename)
            with patch.object(session, "_sp_dir_paths", return_value={}), \
                 patch.object(session, "base", return_value=AN.AndroidBase(None, None)), \
                 patch("ffd.containers.parse_sp") as parse_sp:
                self.assertNotIn("Chapter3", session.sources().labels())
                session.open(filename)
                self.assertIs(session.sources().files("Chapter3"), files)
                self.assertEqual(session.ctx()["sp_paths"]["Chapter3"], path)
                parse_sp.assert_not_called()


class TestMonsterRecords(unittest.TestCase):
    def test_records_and_patch(self):
        boot = boot_with_monsters([(0, 0), None, (5, 1), (0, 0)])
        recs = AN.monster_records(boot)
        self.assertEqual([(r["id"], r["model"], r["variant"]) for r in recs], [(0, 0, 0), (2, 5, 1), (3, 0, 0)])
        self.assertEqual(AN.monsters_using(boot, 0, 0), [0, 3])
        nb = AN.patch_monster_models(boot, {3: (300, 2)})
        self.assertEqual(len(nb), len(boot))
        self.assertEqual([(r["model"], r["variant"]) for r in AN.monster_records(nb)], [(0, 0), (5, 1), (300, 2)])
        with self.assertRaises(KeyError):
            AN.patch_monster_models(boot, {1: (1, 0)})


class TestBuild(unittest.TestCase):
    def test_exact_picture_recipe_checks_visible_rgb_and_all_alpha(self):
        item = self.portset().items[2]
        item.options["verify_pixels"] = True
        donor = Image.new("RGBA", (2, 1), (12, 34, 56, 128))
        donor.putpixel((0, 0), (1, 2, 3, 0))
        item.options["scale"] = 1
        with patch.object(C, "mobile_picture", return_value=donor):
            reference = donor.copy()
            reference.putpixel((0, 0), (9, 8, 7, 0))
            for pixel, matches in [((12, 34, 56, 128), True), ((13, 34, 56, 128), False),
                                   ((12, 34, 56, 127), False)]:
                reference.putpixel((1, 0), pixel)
                base = AN.AndroidBase({"TitleLogo.png": C.png_bytes(reference)})
                batch = B.plan(PortSet(items=[item]), self.sources, base)
                self.assertEqual(bool(batch.converted), matches)
                self.assertEqual(bool(batch.warnings), not matches)
                self.assertFalse(batch.errors)

    def setUp(self):
        self.sources = MobileSources({"Test": {"ene.dat": gif_pack(), "img_etc.dat": gif_pack()}})
        old, _c, _n = C.encode(Image.new("RGBA", (4, 4), (50, 60, 70, 255)), "ICP", 0, (3, 3))
        self.raw = {"mon0_0.dat": old, "boot_data.dat": boot_with_monsters([(0, 0), (0, 0), (7, 0)]),
                    "TitleLogo.png": C.png_bytes(Image.new("RGBA", (2, 2), (1, 1, 1, 255))), "msg0.dat": b"x" * 9}
        self.base = AN.AndroidBase(dict(self.raw))

    def portset(self):
        return PortSet(items=[
            PortItem("monster", {"slot": "Test", "pack": "ene.dat", "entry": 0, "palette": 1}, {"id": 0, "variant": 0}),
            PortItem("monster", {"slot": "Test", "pack": "ene.dat", "entry": 0}, {"mode": "add", "rewire": [1]}),
            PortItem("picture", {"slot": "Test", "pack": "img_etc.dat", "entry": 0}, {"stem": "TitleLogo"},
                     {"scale": 3}),
            PortItem("monster", {"slot": "Test", "pack": "ene.dat", "entry": 9}, {"id": 9})])

    def test_plan(self):
        p = B.plan(self.portset(), self.sources, self.base)
        self.assertEqual(len(p.converted), 3)
        self.assertEqual(len(p.errors), 1)                      # entry 9 does not exist
        self.assertEqual(set(p.raw), {"mon0_0.dat", "mon1_0.dat", "TitleLogo.png", "boot_data.dat"})
        self.assertEqual(set(p.proper), {"mon0_0.png", "mon1_0.png", "TitleLogo.png", "boot_data.dat"})
        mon0 = AN.container_meta(p.raw["mon0_0.dat"])
        self.assertEqual((mon0["container"], mon0["size"], mon0["logical"], mon0["filter"]), ("ICP", (8, 4), (8, 4), 1))
        img = AN.decode_container(p.raw["mon0_0.dat"])
        self.assertEqual(img.getpixel((2, 0)), (90, 91, 92, 255))  # palette 1, scaled 2x
        self.assertEqual(AN.container_meta(p.raw["TitleLogo.png"])["container"], "PNG")   # kept the original's
        self.assertEqual([(r["id"], r["model"]) for r in AN.monster_records(p.raw["boot_data.dat"])],
                         [(0, 0), (1, 1), (2, 7)])
        self.assertEqual(p.rewired, {1: (1, 0)})
        with self.assertRaises(LookupError):
            B.plan(self.portset(), self.sources, self.base, strict=True)

    def test_free_ids_skip_taken_and_party_namespace(self):
        self.assertEqual(self.base.free_id("mon"), 1)
        self.assertEqual(self.base.free_id("mon", taken=[1, 2]), 3)
        with self.assertRaises(ValueError):
            self.base.free_id("mon", start=600)

    def test_writers(self):
        from ffd.containers.obb import dict_to_obb, load_obb_as_dict
        p = B.plan(self.portset(), self.sources, self.base)
        with tempfile.TemporaryDirectory() as d:
            base_obb = os.path.join(d, "base.obb")
            dict_to_obb(self.raw, base_obb)
            out = os.path.join(d, "ported.obb")
            res = B.write_obb(p, base_obb, out)
            back = load_obb_as_dict(out, mode="raw")
            self.assertEqual(back["mon1_0.dat"], p.raw["mon1_0.dat"])
            self.assertEqual(back["msg0.dat"], self.raw["msg0.dat"])
            self.assertEqual(res["added"], ["mon1_0.dat"])
            with self.assertRaises(ValueError):
                B.write_obb(p, base_obb, base_obb)
            bdir = os.path.join(d, "proper")
            os.mkdir(bdir)
            for n in ("mon0_0.png", "msg0.msd"):
                with open(os.path.join(bdir, n), "wb") as f:
                    f.write(b"old")
            sdir = os.path.join(d, "seraph")
            B.write_ffseraph(p, sdir, base_dir=bdir)
            names = set(os.listdir(sdir))
            self.assertTrue({"msg0.msd", "mon0_0.png", "mon0_0.dat", "mon1_0.dat", "TitleLogo.png"} <= names)
            with open(os.path.join(sdir, "mon0_0.png"), "rb") as f:
                self.assertEqual(f.read(), p.proper["mon0_0.png"])

    def test_overlay(self):
        ov = B.Overlay({"a": b"1", "b": b"2"}, {"b": b"3", "c": b"4"})
        self.assertEqual((ov["a"], ov["b"], ov["c"], len(ov), sorted(ov)), (b"1", b"3", b"4", 3, ["a", "b", "c"]))

    def test_proper_view(self):
        v = AN.ProperView(self.raw)
        self.assertIn("mon0_0.png", v)
        self.assertIn("msg0.msd", v)
        self.assertEqual(v["msg0.msd"], self.raw["msg0.dat"])
        self.assertEqual(Image.open(io.BytesIO(v["mon0_0.png"])).size, (4, 4))


def _retail():
    return (os.path.isfile(os.path.join(SP_DIR, "Chapter3.sp")) and os.path.isfile(os.path.join(RAW, "mon0_0.dat"))
            and os.path.isfile(os.path.join(RAW, "bganm.dat")))


@unittest.skipUnless(_retail(), "needs Mobile/Scratchpads/Chapter3.sp and Android/raw_obb")
class TestRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = AN.AndroidBase.from_folders(RAW)
        cls.src = MobileSources.from_paths({"Chapter 3": os.path.join(SP_DIR, "Chapter3.sp")}, cls.base.raw)

    def test_mobile_monster_lands_on_the_android_box(self):
        # ene entry = model id (class_16.method_655); 2x the Mobile picture fills the Android logical box
        it = PortItem("monster", {"slot": "Chapter 3", "pack": "ene.dat", "entry": 0}, {"id": 0, "variant": 0})
        c = C.convert_item(it, self.src, self.base)
        self.assertEqual(c.logical, AN.container_meta(self.base.original_raw("mon0_0"))["logical"])
        self.assertEqual(AN.decode_icp_engine(c.raw)[1], c.logical)

    def test_leftovers_hold_all_twenty_backgrounds(self):
        ids = [i for i, _n in self.src.battle_backgrounds("Android leftovers")]
        self.assertEqual(ids, list(range(20)))
        stems = self.base.stems()
        if len(stems) < 2000:
            self.skipTest("partial raw folder")
        for i, n in self.src.battle_backgrounds("Android leftovers"):
            self.assertIn(f"btlbg{i}_{n - 1}", stems)                 # same palette count as btlbg{i}_*

    def test_chapter_backgrounds_compose(self):
        for i, n in self.src.battle_backgrounds("Chapter 3"):
            im = self.src.battle_background("Chapter 3", i, n - 1)
            self.assertEqual(im.size, MI.BATTLE_BG_SIZE)


@unittest.skipUnless(os.environ.get("FFL_JVM_TESTS") == "1" and os.path.isfile(os.path.join(SP_DIR, "Chapter3.sp")),
                     "set FFL_JVM_TESTS=1 (needs Java and the jar)")
class TestJar(unittest.TestCase):
    def test_battle_backgrounds_pixel_exact(self):
        sys.path.insert(0, os.path.join(PY, "tools"))
        import mobile_oracle
        self.assertEqual(mobile_oracle.main(["bganm", "--sp", "Chapter3"]), 0)


if __name__ == "__main__":
    unittest.main()
