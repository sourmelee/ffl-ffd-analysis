"""Battle UI port (``ffd.ports.battle_ui``): the jar bitmaps, ``sysanm.dat``, the painted
pieces, the window frame and the rebuilt status overlays.

Synthetic tests always run.  The retail tier needs the user's jar
(``Mobile/Final_Fantasy_Legends.jar`` or ``$FFL_MOBILE_JAR``), scratchpads (``Mobile/Scratchpads``)
and raw OBB folder (``Android/raw_obb`` or ``$FFD_RAW_OBB``)."""
import io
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
from ffd.ports import battle_ui as BU  # noqa: E402

SP_DIR = os.path.join(PROJECT, "Mobile", "Scratchpads")
RAW = os.environ.get("FFD_RAW_OBB") or os.path.join(PROJECT, "Android", "raw_obb")
JAR = os.environ.get("FFL_MOBILE_JAR") or os.path.join(PROJECT, "Mobile", "Final_Fantasy_Legends.jar")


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


def bmp(w, h, seed=1):
    """A paletted BMP: index 0 (blue) transparent, other indices coloured per pixel."""
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, 6, (h, w)).astype(np.uint8)
    im = Image.fromarray(idx, "P")
    pal = [0, 0, 255] + [40 * k for k in range(1, 6) for _ in range(3)]
    im.putpalette(pal + [0] * (768 - len(pal)))
    b = io.BytesIO()
    im.save(b, "BMP")
    return b.getvalue(), idx


def overlay_blob():
    """bank 6 entry 0: one runtime-bound image, two sprites; animation 0 loops two frames
    (one part transposed and mirrored, one at alpha 127), animation 1 holds one frame."""
    img = bytes([1, 0])
    spr = bytes([2, 0, 0, 6, 4, 6, 0, 4, 6])
    f0 = bytes([2, 1, 0x20 | 0x80 | 0x40, 0, (-3) & 0xFF, (-2) & 0xFF, 7])
    f1 = bytes([1, 1, 0x10 | 0x80 | 0x40, 1, 2, (-5) & 0xFF, 127])
    seq0 = bytes([2, 0, 1]) + s16(7) + s16(7 + len(f0)) + f0 + f1
    f2 = bytes([3, 1, 0x80 | 0x40, 0, 0, 0])
    seq1 = bytes([1, 0, 0]) + s16(5) + f2
    anm = bytes([2]) + s16(5) + s16(5 + len(seq0)) + seq0 + seq1
    o_img = 6
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return s16(o_img) + s16(o_spr) + s16(o_anm) + img + spr + anm


class TestPieces(unittest.TestCase):
    def test_jar_bitmap_transparency(self):
        raw, idx = bmp(10, 6)
        im = BU.jar_bitmap(raw)
        a = np.asarray(im)
        self.assertTrue(np.array_equal(a[..., 3] == 0, idx == 0))

    def test_sysanm_round_trip_and_replace(self):
        recs = [AnmRecord(n_anims=1, bindings=[(0, 0)], sprites=[[0, 0, 0, 8, 8]], anims=[[1, 0, 0, 0]],
                          keys=[[2, 1, 0]], parts=[[0, 0, 0, 1, 1, 0, bytes((255, 255, 255, 255)), 0.0]])
                for _ in range(3)]
        body = [r.build() for r in recs]
        offs, pos = [], 4 * 5
        for b in body:
            offs.append(pos)
            pos += len(b)
        raw = struct.pack("<i4i", 3, *offs, pos) + b"".join(body)
        sa = BU.SysAnm(raw)
        self.assertEqual(sa.to_bytes(), raw)
        r = sa.record(1)
        r.sprites[0] = [0, 16, 16, 8, 8]
        sa.replace(1, r.build())
        sa2 = BU.SysAnm(sa.to_bytes())
        self.assertEqual(sa2.record(1).sprites[0], [0, 16, 16, 8, 8])
        self.assertEqual(sa2.records[0], body[0])

    def test_pieces_fit_their_rectangles(self):
        bitmaps = {"icon_all.bmp": Image.new("RGBA", (208, 56), (9, 9, 9, 255)),
                   "btl_system.bmp": Image.new("RGBA", (80, 72), (9, 9, 9, 255))}
        seen = {}
        for p in BU.pieces():
            art, at = BU.place(p, bitmaps)
            x, y, w, h = p.clip
            self.assertLessEqual(x + w, 256)
            self.assertLessEqual(y + h, 256)
            for q in seen.get(p.sheet, []):                 # pieces never overlap
                ox = min(x + w, q[0] + q[2]) - max(x, q[0])
                oy = min(y + h, q[1] + q[3]) - max(y, q[1])
                self.assertFalse(ox > 0 and oy > 0, (p.label, q))
            seen.setdefault(p.sheet, []).append(p.clip)
            if p.group == "numbers":
                self.assertEqual((art.size, at), ((16, 16), (x, y)))
        self.assertEqual(len([p for p in BU.pieces() if p.group == "numbers"]), 40)

    def test_edge_strips_follow_method_989(self):
        e = BU.edge_strips()
        top, bottom = np.asarray(e["top"]), np.asarray(e["bottom"])
        self.assertEqual([tuple(top[r, 3, :3]) for r in (0, 2, 4)], list(BU.BORDER))
        self.assertTrue((top[6:, :, 3] == 0).all())
        self.assertEqual([tuple(bottom[r, 3, :3]) for r in (2, 4, 6)], list(BU.BORDER))
        self.assertTrue((bottom[:2, :, 3] == 0).all())
        left = np.asarray(e["left"])
        self.assertTrue(np.array_equal(left.transpose(1, 0, 2), top))


class TestStatusOverlays(unittest.TestCase):
    def test_rebuilt_record_draws_like_the_jar(self):
        """The converted record through FFOracle's Android animation model equals the jar's
        drawing at 2x, every tick, loops and alpha included."""
        btl = pack([pack([]) for _ in range(6)] + [pack([overlay_blob()])])
        raw, _idx = bmp(16, 16, 3)
        bitmap = BU.jar_bitmap(raw)
        sheet = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        android = AnmRecord(n_anims=2, bindings=[(0, 1)], sprites=[[0, 0, 64, 32, 32]])
        rec = BU.status_record(btl, bitmap, sheet, android, [])
        self.assertEqual(rec.n_anims, 2)
        self.assertEqual(rec.loops, [[0, 6, 0]])                # frames 0..1, 2 + 1 Mobile ticks
        for anim in range(2):
            for k, (m, a) in enumerate(BU.status_frames(btl, bitmap, rec, sheet, anim, 9, (64, 64))):
                dm = np.asarray(m.convert("RGB")).astype(int)
                da = np.asarray(a.convert("RGB")).astype(int)
                self.assertLessEqual(int((np.abs(dm - da).max(axis=2) > 8).sum()), 0, (anim, k))
                self.assertGreater(dm.max(), 0)


def _retail():
    need = [JAR, os.path.join(SP_DIR, "ChapterGladiatorHall.sp")] + \
        [os.path.join(RAW, n) for n in ("sysimg0_0.dat", "sysimg1_0.dat", "sysanm.dat")]
    return all(os.path.isfile(p) for p in need)


@unittest.skipUnless(_retail(), "needs the Mobile jar, Mobile/Scratchpads and Android/raw_obb")
class TestRetailUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.containers.sp import parse_sp
        from ffd.ports.android import AndroidBase
        from ffd.ports.sources import jar_files
        cls.files = parse_sp(os.path.join(SP_DIR, "ChapterGladiatorHall.sp"))
        cls.jar = jar_files(JAR)
        base = AndroidBase.from_folders(RAW, None)
        cls.sheets = {k: base.original_image(st) for k, st in BU.SHEETS.items()}
        cls.sysanm = base.file("sysanm.dat")
        cls.res = BU.port_battle_ui(cls.jar, cls.sheets, cls.sysanm, cls.files["btlanm.dat"])

    def test_sysanm(self):
        old, new = BU.SysAnm(self.sysanm), BU.SysAnm(self.res.sysanm)
        self.assertEqual(old.to_bytes(), self.sysanm)
        self.assertEqual(new.records[1], old.records[1])
        self.assertEqual(new.records[2], old.records[2])
        r0 = new.record(0)
        self.assertEqual(r0.sprites[0][1:], [160, 112, 32, 32])                 # the hand
        self.assertEqual([tuple(r0.sprites[s][1:3]) for s in range(24, 28)], list(BU.EDGE_SLOTS))
        o0 = old.record(0)
        for s in range(len(o0.sprites)):
            if s not in (0, 24, 25, 26, 27):
                self.assertEqual(r0.sprites[s], o0.sprites[s], s)
        self.assertEqual(new.record(3).n_anims, old.record(3).n_anims)

    def test_digits(self):
        bit = BU.jar_bitmap(self.jar["btl_system.bmp"])
        sheet = np.asarray(self.res.sheets["sysimg1_0"])
        for r in range(4):
            for d in range(10):
                ref = np.asarray(bit.crop((8 * d, 16 + 8 * r, 8 * d + 8, 24 + 8 * r)).resize((16, 16), Image.NEAREST))
                cell = sheet[16 * r:16 * r + 16, 16 * d:16 * d + 16]
                self.assertTrue(np.array_equal(cell[..., 3] > 0, ref[..., 3] > 0), (r, d))

    def test_status_overlays_match_the_jar(self):
        bit = BU.jar_bitmap(self.jar["btl_system.bmp"])
        for anim in range(self.res.status.n_anims):
            for k, (m, a) in enumerate(BU.status_frames(self.files["btlanm.dat"], bit, self.res.status,
                                                        self.res.sheets["sysimg1_0"], anim, 24)):
                dm = np.asarray(m.convert("RGB")).astype(int)
                da = np.asarray(a.convert("RGB")).astype(int)
                self.assertEqual(int((np.abs(dm - da).max(axis=2) > 8).sum()), 0, (anim, k))


if __name__ == "__main__":
    unittest.main()
