"""Tests for the Effect Player stack: ``ffd.effects.anime`` (MtxAnmData), ``ffd.effects.render``
(the software rasteriser of the draw stream) and ``ffd.services.effects`` (the headless session).

Synthetic tests always run; the retail tier needs ``Android/raw_obb`` (btlefc_sp.dat,
btlanm_sp.dat, efcimg*.dat) and numpy; the GUI smoke test needs tkinter and a display."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

try:
    import numpy as np
except ImportError:          # pragma: no cover
    np = None

from ffd.effects.anime import AnimeData  # noqa: E402

RAW = os.environ.get('FFD_RAW_OBB') or os.path.join(PROJECT, 'Android', 'raw_obb')


def anime_record(sprites, anims, loops, keys, parts, bindings=((3, 38),)):
    """Build one btlanm record (6 section offsets + sections) — layout of MtxAnmData::SetData."""
    s0 = struct.pack('<Ihh', len(anims), len(sprites), len(bindings)) + b''.join(struct.pack('<hh', *b) for b in bindings)
    s1 = b''.join(struct.pack('<5h', *sp) for sp in sprites)
    s2 = b''.join(struct.pack('<4i', *a) for a in anims)
    s3 = b''.join(struct.pack('<3h', *lp) for lp in loops)
    s4 = b''.join(struct.pack('<hhi', *k) for k in keys)
    s5 = b''.join(struct.pack('<hhhhhh4sf', p[0], p[1], p[2], 1, 1, p[3], bytes(p[4]), p[5]) for p in parts)
    secs, off, body = [], 24, b''
    for sec in (s0, s1, s2, s3, s4, s5):
        secs.append(off)
        body += sec
        off += len(sec)
    return struct.pack('<6i', *secs) + body


class TestAnimeData(unittest.TestCase):
    def setUp(self):
        # sprite 0: image 0, uv (0,0) 4×2; sprite 1: image 0, uv (4,0) 2×2
        # anim 0: keys 0..2 (durations 2, 3, 1), loop (1, 4) unlimited; anim 1: same keys, loop
        # (1, 4) only while f <= 3
        # parts: key0 -> sprite 0 at (-2,-1); key1 -> sprite 1 flipped (orient 1), colour stored A,B,G,R
        #        key2 -> sprite 7 (invalid, skipped) + sprite 0 rotated 90°
        self.raw = anime_record(
            sprites=[(0, 0, 0, 4, 2), (0, 4, 0, 2, 2)],
            anims=[(3, 0, 1, 0), (3, 0, 1, 1)],
            loops=[(1, 4, 0), (1, 4, 3)],
            keys=[(2, 1, 0), (3, 1, 1), (1, 2, 2)],
            parts=[(0, -2, -1, 0, (255, 255, 255, 255), 0.0), (1, 5, 6, 1, (0x80, 0x30, 0x20, 0x10), 0.0),
                   (7, 0, 0, 0, (255,) * 4, 0.0), (0, 1, 1, 0, (255,) * 4, 90.0)])
        self.a = AnimeData(self.raw)

    def test_header(self):
        self.assertEqual((self.a.n_anims, self.a.n_sprites, self.a.n_images, self.a.bindings), (2, 2, 1, [(3, 38)]))

    def test_loop_and_key(self):
        # CalcLoopFrame: f < start untouched, else start + (f - start) mod (end - start)
        self.assertEqual([self.a.loop_frame(0, f) for f in range(8)], [0, 1, 2, 3, 1, 2, 3, 1])
        self.assertEqual([self.a.loop_frame(1, f) for f in range(6)], [0, 1, 2, 3, 4, 5])   # limit
        # CalcFrameIndex: subtract durations until negative; last key otherwise
        self.assertEqual([self.a.key_index(0, f) for f in range(7)], [0, 0, 1, 1, 1, 2, 2])

    def test_draw_parts(self):
        p = self.a.draw(0, 0)
        self.assertEqual([(q.image, q.u, q.v, q.w, q.h, q.x, q.y, q.orient) for q in p], [(0, 0, 0, 4, 2, -2, -1, 0)])
        q = self.a.draw(0, 2)[0]
        self.assertEqual((q.u, q.x, q.y, q.orient, q.rgba), (4, 5, 6, 1, (0x10, 0x20, 0x30, 0x80)))
        # anim 0 frame 5 loops to 2 -> key 1; anim 1 frame 5 (past the loop limit) -> key 2,
        # whose invalid sprite is skipped
        self.assertEqual([q.x for q in self.a.draw(0, 5)], [5])
        self.assertEqual([(q.x, q.rot) for q in self.a.draw(1, 5)], [(1, 90.0)])
        # colour multiply (color4b::Mul)
        self.assertEqual(self.a.draw(0, 2, color=(255, 0, 255, 128))[0].rgba, (0x10, 0, 0x30, 0x40))
        self.assertEqual(self.a.draw(2, 0), [])        # out-of-range animation id draws nothing


@unittest.skipIf(np is None, 'numpy not installed')
class TestRender(unittest.TestCase):
    def tex(self):
        t = np.zeros((2, 4, 4), np.float32)
        t[0, 0] = (1, 0, 0, 1)      # red at texel (0,0)
        t[..., 3] = 1
        return t

    def canvas(self):
        from ffd.effects.render import Canvas
        return Canvas(8, 8, bg=(0, 0, 0))

    def test_orientation_0_and_1(self):
        c = self.canvas()
        c.image(self.tex(), 2, 3, 4, 2, 0, 0, 4, 2, 0, 0xffffffff)
        self.assertEqual(tuple(c.px[3, 2]), (1.0, 0.0, 0.0))            # texel (0,0) at the origin
        self.assertEqual(int((c.px.sum(axis=2) > 0).sum()), 1)           # other texels black-opaque
        c = self.canvas()
        c.image(self.tex(), 2, 3, 4, 2, 0, 0, 4, 2, 1, 0xffffffff)       # mirrored in x
        self.assertEqual(tuple(c.px[3, 5]), (1.0, 0.0, 0.0))

    def test_orientation_4_swaps_axes(self):
        c = self.canvas()
        # case 4: y += w, e1 = (0, -1)·w, e2 = (1, 0)·h -> texel (0,0) lands at (x, y + w - 1)
        c.image(self.tex(), 0, 0, 4, 2, 0, 0, 4, 2, 4, 0xffffffff)
        self.assertEqual(tuple(c.px[3, 0]), (1.0, 0.0, 0.0))

    def test_flip_matrix_and_anchor(self):
        from ffd.effects.render import FLIP
        self.assertEqual(FLIP[1], (-1, 0, 0, 1))
        self.assertEqual(FLIP[4], (0, 1, -1, 0))
        c = self.canvas()
        c.translate(4, 4)
        c.image(self.tex(), 0, 0, 4, 2, 0, 0, 4, 2, 0, 0xffffffff, anchor=2 | 16)   # centred
        self.assertEqual(tuple(c.px[3, 2]), (1.0, 0.0, 0.0))

    def test_blend_modes(self):
        # 7 = (DST_COLOR, ONE_MINUS_SRC_COLOR): s·d + d·(1 − s) = d, i.e. visually a no-op
        from ffd.effects.render import Canvas
        for mode, dst, expect in ((1, 0.5, 0.75), (2, 0.5, 1.0), (4, 0.5, 0.5), (7, 0.5, 0.5), (0, 0.5, 1.0)):
            c = Canvas(1, 1, bg=(dst, dst, dst))
            c.blend = mode
            t = np.ones((1, 1, 4), np.float32)
            t[..., 3] = 0.5 if mode in (1, 2) else 1.0
            c.image(t, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0xffffffff)
            self.assertAlmostEqual(float(c.px[0, 0, 0]), expect, places=5, msg=f'mode {mode}')

    def test_alpha_test_discards(self):
        from ffd.effects.render import Canvas
        c = Canvas(1, 1, bg=(0.5, 0.5, 0.5))
        c.blend = 0
        t = np.ones((1, 1, 4), np.float32)
        t[..., 3] = 0.005                                                  # below GREATER 0.01
        c.image(t, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0xffffffff)
        self.assertAlmostEqual(float(c.px[0, 0, 0]), 0.5)


def _retail():
    return np is not None and all(os.path.isfile(os.path.join(RAW, f)) for f in ('btlefc_sp.dat', 'btlanm_sp.dat'))


@unittest.skipUnless(_retail(), 'needs numpy + Android/raw_obb (btlefc_sp.dat, btlanm_sp.dat, efcimg*)')
class TestRetailSession(unittest.TestCase):
    def session(self):
        from ffd.services.assets import AssetSource
        from ffd.services.effects import EffectSession
        return EffectSession(AssetSource(raw_dir=RAW))

    def test_every_anime_record_parses(self):
        from ffd.services.effects import archive_index
        raw = open(os.path.join(RAW, 'btlanm_sp.dat'), 'rb').read()
        n = 0
        for b, cnt in archive_index(raw):
            for e in range(cnt):
                a = AnimeData.from_archive(raw, b, e)
                for i in range(a.n_anims):
                    for f in range(0, a.total_duration(i) + 1, 4):
                        a.draw(i, f)
                n += 1
        self.assertGreater(n, 150)

    def test_opening_logo(self):
        s = self.session()
        s.base_pos = [320.0, 150.0]          # the opening's base object on screen
        s.load(7, 72)
        self.assertEqual([L.label for L in s.layers][1:], ['1: animation btlanm 7/3',
            '2: animation btlanm 7/3', '3: animation btlanm 7/3'])
        r = s.render(0)
        self.assertEqual(r.stats['quads'], 3)
        self.assertEqual(r.stats['missing'], [])
        self.assertEqual(r.image.size, (640, 384))

    def test_scrub_back_matches_forward(self):
        s = self.session()
        s.load(6, 44)
        fwd = [s.evaluate(f).kps for f in range(40)]
        back = [s.evaluate(f).kps for f in (39, 5, 33, 17, 0)]
        self.assertEqual(back, [fwd[39], fwd[5], fwd[33], fwd[17], fwd[0]])

    def test_every_effect_evaluates(self):
        s = self.session()
        bad = []
        for b, cnt in s.index():
            for e in range(cnt):
                try:
                    s.load(b, e)
                    s.evaluate(0)
                    s.evaluate(min(8, max(0, s.duration - 1)))
                except Exception as ex:
                    bad.append((b, e, repr(ex)))
        self.assertEqual(bad, [])


def _display():
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(_display() and np is not None, 'needs tkinter + a display')
class TestWorkbenchSmoke(unittest.TestCase):
    def test_every_view_builds(self):
        from ffd.gui_core.app import FFDApp
        app = FFDApp()
        try:
            app.update()
            self.assertEqual(len(app.tabs), 1)               # only the start view is built
            for cls in app.TAB_ORDER:
                app.show_view(cls)
                app.update()
            self.assertEqual(len(app.tabs), len(app.TAB_ORDER))
        finally:
            app.destroy()


if __name__ == '__main__':
    unittest.main()
