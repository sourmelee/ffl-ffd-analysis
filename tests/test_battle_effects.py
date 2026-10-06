"""Battle effects: the Mobile effect engine (``ffd.mobile.effects``), the Android archives
(``ffd.effects.archive``) and the Mobile -> Android conversion (``ffd.ports.effects``).

Synthetic tests always run.  The retail tier needs the user's scratchpads
(``Mobile/Scratchpads``) and raw OBB folder (``Android/raw_obb`` or ``$FFD_RAW_OBB``); the
JVM tier additionally needs ``FFL_JVM_TESTS=1``, Java and the jar."""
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

from ffd.mobile import effects as ME  # noqa: E402
from ffd.effects.archive import Archive, EfcRecord, AnmRecord, anm_record_end  # noqa: E402
from ffd.effects import keyframe as K  # noqa: E402
from ffd.effects.anime import AnimeData  # noqa: E402
from ffd.effects import render as R  # noqa: E402
from ffd.ports import effects as PE  # noqa: E402

SP_DIR = os.path.join(PROJECT, "Mobile", "Scratchpads")
RAW = os.environ.get("FFD_RAW_OBB") or os.path.join(PROJECT, "Android", "raw_obb")


def s16(v):
    return struct.pack(">h", v)


def pack(entries):
    """A Mobile pack: BE u32 offsets (entries + end), then the entries."""
    off = 4 * (len(entries) + 1)
    head, body = b"", b""
    for e in entries:
        head += struct.pack(">I", off + len(body))
        body += e
    head += struct.pack(">I", off + len(body))
    return head + body


def fill_effect():
    """One fill layer (4 x 4 red, alpha 128) moving linearly from (10, 20) to (50, 60) over
    four frames; duration 6."""
    layer = bytes([0x02]) + s16(-1) + bytes([1, 0, 0]) + bytes([2, 0, 0, 4, 1])
    head_len = 11
    params_at = head_len + len(layer)                       # 22
    params = s16(1) + s16(2) + bytes([0, 64, 255, 0, 0, 4, 4, 128])
    motions_at = params_at + len(params)                    # 34
    motions = s16(2) + s16(4) + s16(10) + bytes([0]) + s16(10) + s16(20) + bytes([1]) + \
        bytes([0]) + s16(50) + s16(60) + bytes([0])
    events_at = motions_at + len(motions)
    rec = s16(6) + s16(params_at) + s16(motions_at) + s16(events_at) + s16(events_at + 1) + bytes([1]) + \
        layer + params + motions + bytes([0]) + bytes([0])
    return pack([pack([rec])])


def anim_blob(attrs=range(8)):
    """One image, two sprites (4 x 4 and 4 x 2), one animation with a single frame holding
    sprite 1 under every attribute in ``attrs`` and sprite 0 plain."""
    img = bytes([1, 0])
    spr = bytes([2, 0, 0, 4, 4, 4, 0, 4, 2])
    parts = b""
    n = 0
    for i, a in enumerate(attrs):
        parts += bytes([0x20 | 0x80 | 0x40, 1, (i * 7) & 0xff, (i * 5) & 0xff, a])   # s8 x, s8 y, attr
        n += 1
    parts += bytes([0x80 | 0x40, 0, 2, 3])
    n += 1
    frame = bytes([1, n]) + parts
    seq = bytes([1, 0, 0]) + s16(5) + frame
    anm = bytes([1]) + s16(3) + seq
    o_img = 6
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return s16(o_img) + s16(o_spr) + s16(o_anm) + img + spr + anm


def sheet():
    """An 8 x 4 picture with a different colour per pixel (orientation is visible)."""
    im = Image.new("RGBA", (8, 4))
    for y in range(4):
        for x in range(8):
            im.putpixel((x, y), (30 * x + 10, 60 * y + 5, 200 - 20 * x, 255))
    return im


class TestJavaArithmetic(unittest.TestCase):
    def test_division_truncates(self):
        self.assertEqual(ME.jdiv(-7, 2), -3)
        self.assertEqual(ME.jdiv(7, -2), -3)
        self.assertEqual(ME.jmod(-7, 2), -1)

    def test_curve_ends(self):
        # class_20.method_968 passes through b at u = 0 and c at u = 256
        self.assertEqual(ME.curve(0, 10, 50, 60, 0), 10)
        self.assertEqual(ME.curve(0, 10, 50, 60, 256), 50)


class TestMobileEngine(unittest.TestCase):
    def test_fill_layer_moves_and_draws(self):
        efc = fill_effect()
        self.assertEqual(list(ME.iter_records(efc)), [(0, 0)])
        rec = ME.parse_record(efc, 0, 0)
        self.assertEqual((rec.duration, len(rec.layers), rec.n_params, rec.n_motions), (6, 1, 1, 2))
        eng = ME.Engine(efc, b"")
        ef = eng.start(0, 0)
        pos = []
        for _ in range(6):
            eng.step()
            p = ef.objs[0].pic
            pos.append((p.x, p.y))
        self.assertEqual(pos, [(10, 20), (20, 30), (30, 40), (40, 50), (50, 60), (50, 60)])
        self.assertFalse(ef.alive)
        # frame 0 drawn: a 4 x 4 fill centred on (10, 20), red at alpha 128 over black
        eng2 = ME.Engine(efc, b"")
        eng2.start(0, 0)
        eng2.step()
        cv = ME.render(eng2, lambda s: None, (0, 0, 0), as_canvas=True)
        self.assertEqual(tuple(cv.px[18, 8]), (128, 0, 0))
        self.assertEqual(tuple(cv.px[21, 11]), (128, 0, 0))
        self.assertEqual(tuple(cv.px[22, 12]), (0, 0, 0))

    def test_strict_drawing_rejects_bad_attributes(self):
        pic = ME.Picture()
        pic.load(anim_blob(attrs=[9]), 0)
        pic.slots = [0]
        pic.x = pic.y = 40
        cv = ME.Canvas(240, 184, (0, 0, 0))
        im = sheet()
        with self.assertRaises(ME.JarCrash):
            ME.draw_picture(cv, pic, lambda s: im, strict=True)
        ME.draw_picture(cv, pic, lambda s: im)          # lenient: low three bits

    def test_empty_entry_loads_the_next(self):
        pk = pack([b"", b"", b"x" * 8])
        self.assertEqual(ME.jar_entry(pk, 0), 2)
        self.assertEqual(ME.jar_entry(pk, 2), 2)


class TestAndroidArchive(unittest.TestCase):
    def _archive(self):
        recs = [EfcRecord(duration=d, layers=[[1, 0, 0, 0, 0, 0, 0, 0]]).build() for d in (3, 7)]
        bank = struct.pack("<i", 2)
        offs = [4 * 4, 4 * 4 + len(recs[0])]
        bank += struct.pack("<2i", *offs) + struct.pack("<i", 4 * 4 + len(recs[0]) + len(recs[1]))
        bank += recs[0] + recs[1]
        raw = struct.pack("<i", 1) + struct.pack("<i", 12) + struct.pack("<i", 12 + len(bank)) + bank
        return raw

    def test_round_trip_and_edits(self):
        raw = self._archive()
        a = Archive(raw)
        self.assertEqual(a.to_bytes(), raw)
        self.assertEqual(EfcRecord.parse(*a.record(0, 1)).duration, 7)
        a.replace(0, 0, EfcRecord(duration=11).build())
        new = a.append(0, EfcRecord(duration=13).build())
        self.assertEqual(new, 2)
        b = Archive(a.to_bytes())
        self.assertEqual([EfcRecord.parse(*b.record(0, e)).duration for e in range(3)], [11, 7, 13])
        self.assertEqual(len(b.to_bytes()), len(a.to_bytes()))

    def test_record_structures(self):
        r = EfcRecord(duration=4, layers=[[0, 3, 4, 150, 1, 0, 0, 0]], tracks=[[0, 1, 0, 0, 0]],
                      keys=[[0, 0, 0]], loops=[[0, 2, 0]])
        r.add_value(8, struct.pack("<ihhhhf", 1, 1, 0, 0, 0, 1.0))
        out = EfcRecord.parse(r.build())
        self.assertEqual((out.duration, out.layers, out.keys, out.loops), (4, r.layers, r.keys, r.loops))
        self.assertEqual(out.value(8, 0), r.value(8, 0))
        self.assertEqual(out.build(), r.build())
        a = AnmRecord(n_anims=1, bindings=[(2, 1000)], sprites=[[0, 0, 0, 8, 8]], anims=[[1, 0, 0, 0]],
                      keys=[[2, 1, 0]], parts=[[0, 4, -4, 1, 1, 5, bytes((255, 255, 255, 255)), 0.0]])
        b = AnmRecord.parse(a.build())
        self.assertEqual((b.bindings, b.sprites, b.keys, b.parts), (a.bindings, a.sprites, a.keys, a.parts))
        self.assertEqual(b.build(), a.build())


class TestConversion(unittest.TestCase):
    def test_flips_and_orientations_match_the_jar(self):
        """A converted animation drawn by the Android renderer equals the Mobile drawing at 2x,
        for every sprite attribute under every layer flip (the jar's non-rigid flips)."""
        im = sheet()
        tex = np.asarray(im.resize((16, 8), Image.NEAREST), np.float32) / 255.0
        for flip in range(8):
            pic = ME.Picture()
            pic.load(anim_blob(), 0)
            pic.slots = [0]
            pic.x, pic.y = 60, 50
            pic.flags = (2 if flip & 1 else 0) | (4 if flip & 2 else 0) | (8 if flip & 4 else 0)
            cv = ME.Canvas(120, 100, (0, 0, 0))
            ME.draw_picture(cv, pic, lambda s: im)
            mob = np.asarray(cv.image().resize((240, 200), Image.NEAREST)).astype(int)
            rec, _t = PE.anim_record(pic, [(2, 1000)], PE.TextureBank(), [], flips=(flip,))
            ad = AnimeData(rec.build(), 0)
            ac = R.Canvas(240, 200, (0.0, 0.0, 0.0))
            ac.translate(120, 100)
            for p in ad.draw(0, 0):
                ac.push()
                ac.translate(p.x, p.y)
                ac.image(tex, 0, 0, p.w, p.h, p.u, p.v, p.w, p.h, p.orient, 0xffffffff, 9)
                ac.pop()
            andr = np.asarray(ac.to_image()).astype(int)
            self.assertTrue(np.array_equal(mob, andr), f"layer flip {flip}")

    def test_fill_effect_position_track(self):
        files = {"btlefc.dat": fill_effect(), "btlanm.dat": b""}
        tr = PE.trace_effect(files, 0, 0)
        self.assertEqual([fr[0].pos for fr in tr.frames],
                         [(10, 20), (20, 30), (30, 40), (40, 50), (50, 60), (50, 60)])
        conv = PE.convert_effect(tr, None, PE.TextureBank(), "test")
        rec = conv.record
        self.assertEqual(rec.duration, 2 * 6)
        self.assertEqual([L[1] for L in rec.layers], [5])
        d = K.EffectData(rec.build(), 0)
        kps = [K.KeyFrameParam() for _ in range(d.nlayers)]
        view = K.View(640, 384)
        for k in range(6):
            for tick in (2 * k, 2 * k + 1):
                K.set_view_param(d, kps, tick, view)
                kp = kps[0]
                x = kp.gf(0x98) + kp.gf(0xa4) + 320
                y = kp.gf(0x9c) + kp.gf(0xa8) + 192
                self.assertEqual((x, y), PE.android_point(tr.frames[k][0].pos), f"tick {tick}")
                self.assertEqual(kp.gi(0), 1)
                self.assertAlmostEqual(kp.gf(0x78), 128 / 255.0, places=5)


def _retail(*names):
    paths = [os.path.join(SP_DIR, "ChapterGladiatorHall.sp")] + [os.path.join(RAW, n) for n in names]
    return all(os.path.isfile(p) for p in paths)


@unittest.skipUnless(os.path.isfile(os.path.join(RAW, "btlefc_sp.dat")), "needs Android/raw_obb")
class TestRetailArchives(unittest.TestCase):
    def test_archives_write_back_identical(self):
        for name in ("btlefc_sp.dat", "btlanm_sp.dat"):
            with open(os.path.join(RAW, name), "rb") as f:
                raw = f.read()
            self.assertEqual(Archive(raw).to_bytes(), raw, name)

    def test_records_rebuild_identical(self):
        with open(os.path.join(RAW, "btlefc_sp.dat"), "rb") as f:
            raw = f.read()
        a = Archive(raw)
        n = 0
        for b in range(a.bank_count()):
            offs = a.banks[b]["offsets"]
            for e in range(len(offs)):
                nxt = offs[e + 1] if e + 1 < len(offs) else a.banks[b]["size"]
                if nxt <= offs[e]:
                    continue                     # an entry sharing another record's bytes
                o = a.record_offset(b, e)
                self.assertEqual(EfcRecord.parse(raw, o).build(), raw[o:a.banks[b]["start"] + nxt], (b, e))
                n += 1
        self.assertGreater(n, 600)
        with open(os.path.join(RAW, "btlanm_sp.dat"), "rb") as f:
            raw = f.read()
        a = Archive(raw)
        for b in range(a.bank_count()):
            for e in range(a.entry_count(b)):
                end = anm_record_end(a, b, e)
                if end is None:
                    continue
                o = a.record_offset(b, e)
                self.assertEqual(AnmRecord.parse(raw, o, end).build(), raw[o:end], (b, e))


@unittest.skipUnless(_retail("btlefc_sp.dat", "btlanm_sp.dat", "boot_data.dat"),
                     "needs Mobile/Scratchpads and Android/raw_obb")
class TestRetailConversion(unittest.TestCase):
    """Converted records drawn by the Android effect model equal the Mobile model at 2x."""

    @classmethod
    def setUpClass(cls):
        from ffd.containers.sp import parse_sp
        cls.files = parse_sp(os.path.join(SP_DIR, "ChapterGladiatorHall.sp"))

    def test_shared_effects(self):
        from ffd.services.assets import AssetSource
        with open(os.path.join(RAW, "btlefc_sp.dat"), "rb") as f:
            efc = f.read()
        with open(os.path.join(RAW, "btlanm_sp.dat"), "rb") as f:
            anm = f.read()
        porter = PE.EffectPorter(efc, anm)
        traces = {}
        for be in ((4, 0), (4, 18), (4, 40), (1, 6), (3, 0), (5, 4), (5, 6)):
            tr = PE.trace_effect(self.files, *be, render=True)
            traces[be] = (tr, porter.port(tr, "GH", be))
        assets = PE.OverlayAssets(porter.files(), AssetSource(raw_dir=RAW))
        for be, (tr, r) in traces.items():
            res = PE.compare(tr, assets, *be, hide=set(range(len(r.conversion.kept_layers))))
            worst = max(d for _k, _iou, d in res)
            self.assertLessEqual(worst, 0.03, f"{be}: {res}")

    def test_pairing(self):
        with open(os.path.join(RAW, "boot_data.dat"), "rb") as f:
            ab = f.read()
        pairs = PE.effect_pairs(self.files["boot_data.dat"], ab)
        self.assertGreater(len(pairs), 150)
        # Android split the elemental barrier effect (Mobile 4:99, palettes 0..7) into 247..254
        self.assertEqual(PE.mobile_source_for(pairs, 4, 250), (4, 99, 0))
        self.assertEqual(PE.mobile_source_for(pairs, 4, 0), (4, 0, -1))


@unittest.skipUnless(os.environ.get("FFL_JVM_TESTS") == "1", "set FFL_JVM_TESTS=1 (needs Java and the jar)")
class TestJarParity(unittest.TestCase):
    def test_effects_family(self):
        sys.path.insert(0, os.path.join(PY, "tools"))
        import mobile_oracle
        rc = mobile_oracle.main(["effects", "--sp", "Chapter3", "--records", "4:0-30;5:0-8;1:0-12", "--random", "1"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
