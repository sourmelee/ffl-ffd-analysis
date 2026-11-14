"""Party battle sheets (``ffd.sprites.battle_spec``): coordinate maps against the Android
renderer, the derivation (placements, turned poses, conflicts, shared and nested rectangles),
the spec through ``mobile_to_android`` and ``parse_btl_anm``'s frame order.

Synthetic tests always run.  The retail tier needs the user's scratchpads
(``Mobile/Scratchpads``) and raw OBB folder (``Android/raw_obb`` or ``$FFD_RAW_OBB``)."""
import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ffd.effects.archive import AnmRecord  # noqa: E402
from ffd.effects import render as R  # noqa: E402
from ffd.sprites import battle_spec as BS  # noqa: E402

SP_DIR = os.path.join(PROJECT, "Mobile", "Scratchpads")
RAW = os.environ.get("FFD_RAW_OBB") or os.path.join(PROJECT, "Android", "raw_obb")
MAPPINGS = os.path.join(PY, "ffd", "sprites", "mappings")


def s16(v):
    return struct.pack(">h", v)


def pack(entries):
    off = 4 * (len(entries) + 1)
    head, body = b"", b""
    for e in entries:
        head += struct.pack(">I", off + len(body))
        body += e
    head += struct.pack(">I", off + len(body))
    return head + body


def mobile_blob(frames_per_anim):
    """A party record over one runtime image: three 16 x 24 sprites side by side; each
    animation is a list of frames (sprite, x, y, attr)."""
    img = bytes([1, 0])
    spr = bytes([3]) + b"".join(bytes([16 * k, 0, 16, 24]) for k in range(3))
    seqs = []
    for frames in frames_per_anim:
        body, offs = b"", []
        head_len = 3 + 2 * len(frames)
        for (sp, x, y, attr) in frames:
            offs.append(head_len + len(body))
            body += bytes([1, 1, 0x20 | 0x80 | 0x40, sp, x & 0xFF, y & 0xFF, attr])
        seqs.append(bytes([len(frames), 0, 0]) + b"".join(s16(o) for o in offs) + body)
    head = 1 + 2 * len(seqs)
    offs, pos = [], head
    for sq in seqs:
        offs.append(pos)
        pos += len(sq)
    anm = bytes([len(seqs)]) + b"".join(s16(o) for o in offs) + b"".join(seqs)
    o_img = 6
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return s16(o_img) + s16(o_spr) + s16(o_anm) + img + spr + anm


def android_rec(sprites, anims):
    """AnmRecord: ``sprites`` [(u, v, w, h)], ``anims`` = per animation a list of keys
    (sprite, x, y, orient)."""
    r = AnmRecord(n_anims=len(anims), bindings=[(0, 0)], sprites=[[0, *s] for s in sprites])
    for keys in anims:
        r.anims.append([len(keys), len(r.keys), 0, 0])
        for (sp, x, y, o) in keys:
            r.keys.append([2, 1, len(r.parts)])
            r.parts.append([sp, x, y, 1, 1, o, bytes((255, 255, 255, 255)), 0.0])
    return r


def sheet(seed=5):
    """A 48 x 24 Mobile sheet with distinct opaque pixels in three 12 x 20 figures."""
    rng = np.random.default_rng(seed)
    a = np.zeros((24, 48, 4), np.uint8)
    for k in range(3):
        a[2:22, 16 * k + 2:16 * k + 14, :3] = rng.integers(20, 255, (20, 12, 3))
        a[2:22, 16 * k + 2:16 * k + 14, 3] = 255
    return Image.fromarray(a, "RGBA")


class TestCoordinates(unittest.TestCase):
    def test_dest_matches_the_renderer(self):
        """Every texel lands where ``_android_dest`` says, for all eight orientations."""
        w, h = 6, 4
        tex = np.zeros((h, w, 4), np.float32)
        for j in range(h):
            for i in range(w):
                tex[j, i] = ((i + 1) / 16.0, (j + 1) / 16.0, 0.5, 1.0)
        for o in range(8):
            cv = R.Canvas(32, 32, (0, 0, 0))
            cv.blend = 0
            cv.translate(10, 12)
            cv.translate(-3, -5)
            cv.image(tex, 0, 0, w, h, 0, 0, w, h, o, 0xFFFFFFFF, 9)
            dx, dy = BS._android_dest(w, h, o, 7, 7)
            for j in range(h):
                for i in range(w):
                    px = cv.px[dy[j, i], dx[j, i]]
                    self.assertAlmostEqual(px[0], (i + 1) / 16.0, places=4, msg=(o, i, j))
                    self.assertAlmostEqual(px[1], (j + 1) / 16.0, places=4, msg=(o, i, j))

    def test_fit_source_all_transforms(self):
        for t in range(8):
            src = BS.Source((16, 0, 16, 24), t, 5 if t & 4 else 9, -3)
            cm = src.cell_map(48, 48)
            self.assertEqual(BS.fit_source(cm, (16, 0, 16, 24)), src, t)


class TestDerive(unittest.TestCase):
    def setUp(self):
        # Mobile: a0 sprite 0, a1 sprite 1, a2 sprite 1 turned (attr 4), a3 walk [2, 1, 2, 1]
        self.mob = BS.parse_anim(mobile_blob([
            [(0, -8, -12, 0)], [(1, -8, -12, 0)], [(1, -13, -6, 4)],
            [(2, -8, -12, 0), (1, -8, -12, 0), (2, -8, -12, 0), (1, -8, -12, 0)]]))
        # Android: cells at pitch 50; a2 reuses cell 1 turned; a3 starts on cell 0 (a pose Android
        # changed), sprite 3 shares cell 2's rectangle, sprite 4 sits inside cell 0
        self.rec = android_rec([(1, 1, 48, 48), (51, 1, 48, 48), (101, 1, 48, 48), (101, 1, 48, 48),
                                (9, 3, 32, 24)],
                               [[(0, -24, -24, 0)], [(1, -24, -24, 0)], [(1, -24, -24, 4)],
                                [(0, -24, -24, 0), (1, -24, -24, 0), (3, -24, -24, 0), (1, -24, -24, 0)]])
        self.der = BS.derive(self.mob, self.rec, 1, 1)

    def test_choices(self):
        c = self.der.choices
        self.assertEqual(c[0].source, BS.Source((0, 0, 16, 24), 0, 8, 0))          # a0 wins the tie
        self.assertEqual([(a.rect, [s.anim for s in sl]) for a, sl in c[0].alternatives],
                         [((32, 0, 16, 24), [3])])
        # cell 1: three upright slots against one turned slot that needs another placement
        self.assertEqual(c[1].source, BS.Source((16, 0, 16, 24), 0, 8, 0))
        self.assertEqual(len(c[1].slots), 3)
        self.assertEqual([s.anim for s in c[1].alternatives[0][1]], [2])
        self.assertEqual(c[2].source, BS.Source((32, 0, 16, 24), 0, 8, 0))
        self.assertEqual((c[3].source, c[3].inside), (None, 2))                   # same rectangle
        self.assertEqual((c[4].source, c[4].inside), (None, 0))                   # nested
        self.assertEqual(len(self.der.notes), 2)

    def test_compare_and_spec(self):
        ms = sheet()
        conv = BS.convert_sheet(ms, self.der, (256, 64))
        diff = {(a, k): d for a, k, d in BS.compare(self.mob, self.rec, ms, conv)}
        self.assertEqual({k for k, d in diff.items() if d}, {(2, 0), (3, 0)})   # the two conflicts
        # the spec through the converter paints the same sheet
        from ffd.sprites.mobile_to_android import convert_mobile_sheet_to_android
        spec = BS.spec_from(self.der, mobile_size=(48, 24), output_size=(256, 64))
        frames = [{"x": s[1], "y": s[2], "w": s[3], "h": s[4]} for s in self.rec.sprites]
        out = convert_mobile_sheet_to_android(ms, {"frames": frames}, spec)
        self.assertTrue(np.array_equal(np.asarray(out.convert("RGBA")), np.asarray(conv)))
        self.assertEqual(spec["android_target"]["btl_sub"], 1)
        self.assertEqual(spec["frame_map"]["0"]["alternatives"][0]["anims"], [3])

    def test_turned_only_pose_keeps_its_transform(self):
        """A Mobile part turned where the Android one is upright bakes the turn into the cell
        (the menu record's KO pose)."""
        rec = android_rec([(0, 0, 50, 48)], [[(0, -25, -24, 0)], [], [(0, -25, -24, 0)]])
        rec.anims[1] = [0, 0, 0, 0]
        der = BS.derive(self.mob, rec, 1, 9)
        self.assertEqual(der.choices[0].source, BS.Source((0, 0, 16, 24), 0, 9, 0))
        self.assertEqual(der.choices[0].alternatives[0][0], BS.Source((16, 0, 16, 24), 4, -1, 12))
        ms = sheet()
        e = BS._entry(BS.Source((16, 0, 16, 24), 4, -1, 12), 50, 48)
        self.assertEqual((e["transform"], e["mobile_col"], e["x_offset"], e["y_offset"]), (4, 1, -2, -4))
        # painted through the converter the turned entry equals paint()
        from ffd.sprites.mobile_to_android import _place_in_destination
        from ffd.mobile.anim import transform
        cell = transform(ms.crop((16, 0, 32, 24)), 4)
        placed = _place_in_destination(cell, 50, 48, 2, "center", "bottom", False, e["x_offset"], e["y_offset"])
        ref = BS.paint(ms, BS.Source((16, 0, 16, 24), 4, -1, 12), 50, 48)
        self.assertTrue(np.array_equal(np.asarray(placed), np.asarray(ref)))


class TestPropFit(unittest.TestCase):
    def test_prop_frame_fits_fixed_edges(self):
        from ffd.sprites.mobile_to_android import convert_mobile_sheet_to_android

        mobile = Image.new("RGBA", (4, 3), (20, 40, 60, 255))
        mobile.paste((60, 40, 20, 255), (2, 0, 4, 3))
        spec = {
            "mobile_source": {"cell_w": 4, "cell_h": 3, "cols": 1, "rows": 1},
            "android_target": {"output_size": [16, 12], "scale": 2},
            "extra_frames": [{"android_rect": [2, 3, 12, 7], "mobile_col": 0,
                              "mobile_row": 0, "fit_to_rect": True}],
        }
        result = convert_mobile_sheet_to_android(mobile, {"frames": []}, spec)
        self.assertEqual(result.getbbox(), (2, 3, 14, 10))
        self.assertEqual(result.getpixel((2, 9)), (20, 40, 60, 255))
        self.assertEqual(result.getpixel((13, 9)), (60, 40, 20, 255))


class TestParseBtlAnm(unittest.TestCase):
    def test_frames_in_engine_order(self):
        from ffd.animation.parser import parse_btl_anm
        rec = android_rec([(51, 1, 48, 48), (9, 3, 32, 24)], [[(0, -24, -24, 0)]]).build()
        bank = struct.pack("<i2i", 1, 12, 12 + len(rec)) + rec
        raw = struct.pack("<i2i", 1, 12, 12 + len(bank)) + bank
        e = parse_btl_anm(raw)[0]
        self.assertEqual([(f["x"], f["y"], f["w"], f["h"]) for f in e["frames"]],
                         [(51, 1, 48, 48), (9, 3, 32, 24)])

    def test_animation_tab_seed_in_engine_order(self):
        # parse_field_anm keeps its frame x / y transposed (contradictions #63); the
        # Animation tab's "Seed from field_anm" must swap them back.
        from ffd.animation.parser import parse_field_anm
        from ffd.animation.sprite_grid import seed_geo_from_fa_entry
        rec = android_rec([(51, 1, 48, 32)], [[(0, -24, -16, 0)]]).build()
        e = parse_field_anm(struct.pack("<II", 1, 8) + rec)[0]
        self.assertEqual((e["frames"][0]["x"], e["frames"][0]["y"]), (1, 51))   # the kept swap
        g = seed_geo_from_fa_entry(e)
        self.assertEqual((g["fx"], g["fy"], g["fw"], g["fh"]), (51, 1, 48, 32))


def _retail():
    return os.path.isfile(os.path.join(SP_DIR, "ChapterGladiatorHall.sp")) and all(
        os.path.isfile(os.path.join(RAW, n)) for n in ("btlanm_sp.dat", "boot_data.dat", "chara_set.dat"))


@unittest.skipUnless(_retail(), "needs Mobile/Scratchpads and Android/raw_obb")
class TestRetailParty(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.containers.sp import parse_sp

        def rd(name):
            with open(os.path.join(RAW, name), "rb") as f:
                return f.read()
        cls.files = parse_sp(os.path.join(SP_DIR, "ChapterGladiatorHall.sp"))
        cls.anm, cls.boot, cls.cs = rd("btlanm_sp.dat"), rd("boot_data.dat"), rd("chara_set.dat")

    def test_committed_specs_are_derived(self):
        battle, menu, _d = BS.default_specs(self.files["btlanm.dat"], self.anm)
        for name, sp in ((BS.JOB_SPEC, battle), (BS.MENU_SPEC, menu)):
            with open(os.path.join(MAPPINGS, name), encoding="utf-8") as f:
                cur = json.load(f)
            self.assertEqual(cur["frame_map"], sp["frame_map"], name)
            self.assertEqual(cur["android_target"]["btl_sub"], sp["android_target"]["btl_sub"])

    def test_job_ports(self):
        mem = BS.palette_members(self.cs)
        self.assertEqual({p: v for p, (_n, v) in mem.items()}, {0: 0, 1: 0, 2: 0, 3: 1, 4: 0, 5: 1, 6: 1, 7: 0})
        ports = {jp.stem: jp for jp in BS.job_ports(self.files["boot_data.dat"], self.boot, mem)}
        self.assertEqual(ports["fldchr30_0"].mobile_model, 30)
        self.assertEqual(ports["fldchr30_3"].mobile_model, 31)            # Sarah: the second sheet
        self.assertEqual(ports["fldchr39_5"].mobile_model, 5)             # Alba as Red Mage

    def test_every_job_sheet_poses_like_mobile(self):
        """Converted job sheets drawn by the Android record pose like Mobile in every key except
        the KO pose (9.0, one rectangle also walks) and, where the two Mobile cells differ,
        the first walk frame (13.0)."""
        from ffd.mobile.images import entry_image
        mob = BS.mobile_record(self.files["btlanm.dat"], BS.JOB_RECORD)
        rec = BS.android_record(self.anm, BS.JOB_RECORD)
        der = BS.derive(mob, rec)
        mem = BS.palette_members(self.cs)
        seen = set()
        for jp in BS.job_ports(self.files["boot_data.dat"], self.boot, mem):
            if jp.mobile_model in seen:
                continue
            seen.add(jp.mobile_model)
            ms = entry_image(self.files["chpk.dat"], jp.mobile_model, 0).convert("RGBA")
            a = np.asarray(ms)
            same = np.array_equal(a[0:24, 48:64], a[24:48, 64:80])
            bad = {(x, k) for x, k, d in BS.compare(mob, rec, ms, BS.convert_sheet(ms, der)) if d}
            self.assertEqual(bad, {(9, 0)} if same else {(9, 0), (13, 0)}, jp.mobile_model)
        self.assertGreaterEqual(len(seen), 30)


if __name__ == "__main__":
    unittest.main()
