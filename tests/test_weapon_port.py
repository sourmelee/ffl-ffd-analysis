"""Weapon art port (``ffd.ports.weapons``): the swing animations, the weapon layers of the
converted effects and the weapon pictures.

Synthetic tests always run.  The retail tier needs the user's scratchpads
(``Mobile/Scratchpads``) and raw OBB folder (``Android/raw_obb`` or ``$FFD_RAW_OBB``)."""
import os
import re
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

from ffd.effects.archive import AnmRecord, EfcRecord  # noqa: E402
from ffd.effects.anime import AnimeData  # noqa: E402
from ffd.ports import effects as PE  # noqa: E402
from ffd.ports import weapons as PW  # noqa: E402

SP_DIR = os.path.join(PROJECT, "Mobile", "Scratchpads")
RAW = os.environ.get("FFD_RAW_OBB") or os.path.join(PROJECT, "Android", "raw_obb")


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


def swing_blob():
    """A swing animation over picture 3: one 4 x 4 sprite; animation 0 holds it transposed
    and mirrored (attr 7) at (-1, -3), animation 1 plain at (-4, -4)."""
    img = bytes([1, 1]) + s16(3)
    spr = bytes([1, 0, 0, 4, 4])
    seqs = []
    for x, y, attr in ((-1, -3, 7), (-4, -4, 0)):
        frame = bytes([1, 1, 0x20 | 0x80 | 0x40, 0, x & 0xFF, y & 0xFF, attr])
        seqs.append(bytes([1, 0, 0]) + s16(5) + frame)
    anm = bytes([2]) + s16(5) + s16(5 + len(seqs[0])) + seqs[0] + seqs[1]
    o_img = 6
    o_spr = o_img + len(img)
    o_anm = o_spr + len(spr)
    return s16(o_img) + s16(o_spr) + s16(o_anm) + img + spr + anm


def btlanm():
    return pack([pack([]), pack([]), pack([swing_blob()])])


def android_swing():
    """The Android counterpart: one static pose, the whole 8 x 8 texture up-left of the hand."""
    return AnmRecord(n_anims=1, bindings=[(0, 3)], sprites=[[0, 0, 0, 8, 8]], anims=[[1, 0, 0, 0]],
                     keys=[[2, 1, 0]], parts=[[0, -8, -8, 1, 1, 0, bytes((255, 255, 255, 255)), 0.0]])


def swing_effect():
    """btlefc bank 0 entry 0: one weapon layer (animation kind 2, entry 0) on the base object;
    frames 0-1 play animation 1, frames 2-3 animation 0 mirrored."""
    layer = bytes([0x01]) + s16(0x2000) + bytes([2, 0, 0, 2, 1]) + bytes([1, 0, 0])
    head_len = 11
    params_at = head_len + len(layer)
    p0, p1 = bytes([0x00, 0x00, 1]), bytes([0x80, 0x00, 0])
    params = s16(2) + s16(4) + s16(4 + len(p0)) + p0 + p1
    motions_at = params_at + len(params)
    motions = s16(1) + s16(2) + bytes([1]) + s16(-5) + s16(3) + bytes([0])
    events_at = motions_at + len(motions)
    rec = s16(4) + s16(params_at) + s16(motions_at) + s16(events_at) + s16(events_at + 1) + bytes([1]) + \
        layer + params + motions + bytes([0]) + bytes([0])
    return pack([pack([rec])])


class TestSwingRecords(unittest.TestCase):
    def test_layout_and_flip_blocks(self):
        rec, lay = PW.weapon_record(btlanm(), 0, android_swing())
        self.assertEqual(lay.compat, [(1, 0)])            # the Android pose is Mobile animation 1
        self.assertEqual(lay.n_mobile, 2)
        self.assertEqual(rec.n_anims, 1 + 8 * 2)
        self.assertEqual(rec.bindings, [(0, 3)])
        self.assertEqual(lay.anim_id(0, 0), 1)
        self.assertEqual(lay.anim_id(5, 1), 1 + 5 * 2 + 1)
        ad = AnimeData(rec.build(), 0)
        self.assertEqual(ad.n_anims, 17)
        # every flip block holds the jar's drawing of that flip (2x, orientation mapped)
        for f in range(8):
            for a, (x, y, attr) in enumerate(((-1, -3, 7), (-4, -4, 0))):
                fx, fy, fa = PE.flip_part(x, y, 4, 4, attr, f)
                nk, fk, _nl, _fl = rec.anims[lay.anim_id(f, a)]
                k = rec.keys[fk]
                p = rec.parts[k[2]]
                self.assertEqual((p[1], p[2], p[5]), (2 * fx, 2 * fy, PE.ORIENT[fa]), (f, a))
        # the compat animation is the static first frame of Mobile animation 1, unflipped
        self.assertEqual(rec.anims[0][1], rec.anims[lay.anim_id(0, 1)][1])

    def test_weapon_layers_convert(self):
        files = {"btlefc.dat": swing_effect(), "btlanm.dat": btlanm()}
        _rec, lay = PW.weapon_record(files["btlanm.dat"], 0, android_swing())
        tr = PE.trace_effect(files, 0, 0)
        android = EfcRecord(duration=8, layers=[[0, 3, 2, 0, 0, 0, 0, 0]])     # its own weapon layer
        conv = PE.convert_effect(tr, android, PE.TextureBank(), "test", keep=("events", "actors", "weapons"),
                                 weapons={0: lay})
        rec = conv.record
        self.assertEqual([tuple(L[1:4]) for L in rec.layers], [(3, 2, 0)])   # Android's dropped, Mobile's in
        self.assertEqual(conv.layer_anims, {})                                 # no new btlanm record
        t = rec.layer_tracks(0)[0]
        anims = [(k[0], struct.unpack_from("<ihhhhf", rec.value(8, k[2]))[2]) for k in rec.track_keys(t)]
        self.assertEqual(anims, [(0, lay.anim_id(0, 1)), (4, lay.anim_id(1, 0))])
        # without the weapon port the Mobile weapon layer is left to the Android one
        conv2 = PE.convert_effect(tr, android, PE.TextureBank(), "test", keep=("events", "actors", "weapons"))
        self.assertEqual([tuple(L[1:4]) for L in conv2.record.layers], [(3, 2, 0)])
        self.assertEqual(conv2.kept_layers, [0])


def _retail():
    return os.path.isfile(os.path.join(SP_DIR, "ChapterGladiatorHall.sp")) and all(
        os.path.isfile(os.path.join(RAW, n)) for n in ("btlefc_sp.dat", "btlanm_sp.dat", "boot_data.dat",
                                                       "efcimg0_1_0.dat"))


@unittest.skipUnless(_retail(), "needs Mobile/Scratchpads and Android/raw_obb")
class TestRetailWeapons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.containers.sp import parse_sp
        from ffd.services.assets import AssetSource
        cls.files = parse_sp(os.path.join(SP_DIR, "ChapterGladiatorHall.sp"))
        def rd(name):
            with open(os.path.join(RAW, name), "rb") as f:
                return f.read()
        cls.boot = rd("boot_data.dat")
        cls.porter = PE.EffectPorter(rd("btlefc_sp.dat"), rd("btlanm_sp.dat"))
        stems = [os.path.splitext(n)[0] for n in os.listdir(RAW) if re.match(r"^efcimg0_\d+_\d+\.dat$", n)]
        cls.result = PW.port_weapons(cls.porter, cls.files, stems, cls.boot)
        cls.swings = dict(PW.port_swings(cls.porter, cls.files, "GH", cls.boot))
        cls.assets = PE.OverlayAssets(cls.porter.files(), AssetSource(raw_dir=RAW))

    def test_pictures(self):
        res = self.result
        self.assertEqual(sorted(res.layouts), list(range(9)))
        self.assertGreaterEqual(len(res.textures), 190)
        # Android-only pictures take the picture the same item shows on Mobile
        self.assertEqual(res.textures["efcimg0_2_12"].source, (2, 5))       # Excalibur
        self.assertEqual(res.textures["efcimg0_2_13"].source, (2, 2))       # Ragnarok
        self.assertEqual(res.textures["efcimg0_16_12"].source, (16, 5))     # God Hand
        self.assertTrue(all(t.how in ("palette", "item") for t in res.textures.values()))
        self.assertEqual(res.layouts[1].compat, [(1, 0)])

    def test_swings_match_mobile(self):
        """Converted swings drawn by the Android effect model with the item's Android picture
        equal the Mobile model holding the same item."""
        from ffd.items.parser import parse_items_android
        at = parse_items_android(self.boot)
        cases = ((2, 4, 1), (2, 5, 39), (2, 12, 183), (1, 65, 171), (2, 22, 152), (4, 128, 175))
        for b, e, item in cases:
            r = self.swings[(b, e)]
            self.assertNotIsInstance(r, str, (b, e))
            tr0 = r.conversion.trace
            tr = PE.trace_effect(self.files, tr0.bank, tr0.entry, tr0.variant, render=True, weapon=item)
            pic = (at[item]["body"][43], at[item]["body"][44])
            res = PE.compare(tr, self.assets, b, e, hide=set(range(len(r.conversion.kept_layers))), weapon=pic)
            worst = max(d for _k, _iou, d in res)
            self.assertLessEqual(worst, 0.03, f"{(b, e, item)}: {res}")


if __name__ == "__main__":
    unittest.main()
