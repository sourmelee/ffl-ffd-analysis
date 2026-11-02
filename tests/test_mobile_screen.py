"""Tests for FFL Mobile's field screen — the draw queue, the full-screen effects, the palette
effects, the frame and the mode transitions (``ffd.mobile.draw_queue``, ``field_screen``,
``palette_fx``, ``field_frame``, replay ``ffd.mobile.screen_vectors``).

Tiers:

* **synthetic** (always): hand-worked cases from ``docs/formats/mobile_graphics.md`` §9 (worked
  out by hand, not by running the model), and the jar-recorded fixture
  ``tests/fixtures/mobile_screen_vectors.json`` (synthetic inputs written into the jar; the
  outputs its code produced under the JVM oracle, ``tools/mobile_screen_oracle.py --export``);
* **live** (``FFL_JVM_TESTS=1`` + Java + the jar): a short run of every part — including the
  ones that draw map data (far, layers, charas, the 3D view, the frame, the capture, the view
  switch), which have no fixture.
"""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.mobile import draw_queue as DQ  # noqa: E402
from ffd.mobile import field_frame as FF  # noqa: E402
from ffd.mobile import field_screen as FS  # noqa: E402
from ffd.mobile import palette_fx as PF  # noqa: E402
from ffd.mobile import screen_vectors as SV  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'mobile_screen_vectors.json')


def _bank(n=4, slot=30):
    b = PF.Bank()
    b.st[640 + slot] = n
    b.base[slot] = [10 * i % 256 for i in range(3 * n)]
    b.cur[slot] = list(b.base[slot])
    b.target[slot] = [0] * (3 * n)
    b.pal[slot] = [0] * n
    return b


# ====================================================================== synthetic
class TestPaletteColours(unittest.TestCase):
    def test_modes(self):
        src = [200, 100, 50]                      # y = (6000 + 5900 + 550) / 100 = 124
        self.assertEqual(PF.colours(src, 0, 0, 1), [124, 124, 124])
        self.assertEqual(PF.colours(src, 3, 0, 1), [186, 124, 62])           # sepia: 3y/2, y, y/2
        self.assertEqual(PF.colours(src, 4, 0, 1), [55, 155, 205])           # negative
        self.assertEqual(PF.colours(src, 5, 0x123456, 1), [0, 0, 0])          # black (colour ignored)
        self.assertEqual(PF.colours(src, 6, 0, 1), [255, 255, 255])
        self.assertEqual(PF.colours(src, 7, 0x123456, 1), [0x12, 0x34, 0x56])
        self.assertEqual(PF.colours(src, -1, 0, 1), src)                      # anything else copies
        # tint: min((c + y)·k / 255, 255) — red (200 + 124)·255/255 capped, green (100 + 124)·128/255
        self.assertEqual(PF.colours(src, 1, 0xff8000, 1), [255, 112, 0])
        # grey tinted: y·k / 255
        self.assertEqual(PF.colours(src, 2, 0xff8000, 1), [124, 62, 0])

    def test_short_source_throws(self):
        with self.assertRaises(IndexError):
            PF.colours([1, 2], 0, 0, 1)


class TestPaletteFade(unittest.TestCase):
    def test_fade_two_frames_then_target(self):
        b = _bank(2)
        b.cur[30] = [0, 0, 0, 0, 0, 0]
        PF.fade_to(b, 30, [0, 0, 0, 100, 200, 50], 2, 1)
        self.assertEqual(b.st[30] & 1, 1)
        PF.step_fades(b)                           # t = 1 of 2: entry 1 halfway (entry 0 untouched)
        self.assertEqual(b.pal[30], [0, PF.rgb(50, 100, 25)])
        PF.step_fades(b)                           # t = 2: the target; legs 1 ends it
        self.assertEqual(b.pal[30][1], PF.rgb(100, 200, 50))
        self.assertEqual(b.st[30] & 1, 0)
        self.assertEqual(b.cur[30], [0, 0, 0, 100, 200, 50])

    def test_ping_pong_forever(self):
        b = _bank(2)
        b.cur[30] = [0] * 6
        PF.fade_to(b, 30, [0, 0, 0, 60, 60, 60], 3, 0)
        for _ in range(3):
            PF.step_fades(b)
        self.assertEqual((b.st[128 + 30], b.st[512 + 30], b.st[384 + 30]), (0, 1, 0))   # flipped, legs 0
        PF.step_fades(b)                           # direction 1: t = 3 − 1 = 2
        self.assertEqual(b.pal[30][1], PF.rgb(40, 40, 40))
        self.assertEqual(b.st[30] & 1, 1)

    def test_pause_and_remaining(self):
        b = _bank(2)
        PF.fade_to(b, 30, [0] * 6, 10, 3)
        PF.step_fades(b)
        self.assertEqual(PF.remaining(b, 30), 10 * 3 + (10 - 1))
        PF.pause(b, 30)
        self.assertFalse(PF.running(b, 30))
        PF.step_fades(b)
        self.assertEqual(b.st[128 + 30], 1)       # paused: no count
        PF.resume(b, 30)
        self.assertTrue(PF.running(b, 30))

    def test_frames_zero_shows_at_once(self):
        b = _bank(2)
        PF.fade_to(b, 30, [9, 9, 9, 1, 2, 3], 0, 1)
        self.assertEqual(b.pal[30], [0, PF.rgb(1, 2, 3)])     # entry 0 (transparent) never set
        self.assertEqual(b.cur[30], [9, 9, 9, 1, 2, 3])
        self.assertEqual(b.st[30] & 1, 0)


class TestPaletteBlends(unittest.TestCase):
    def test_rotation_moves_up(self):
        b = _bank(4)
        b.cur[30] = [0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3]
        PF.fx_set(b, 30, 3, 0, 0, 1, 3, 5, False, 0)          # entries 1..3 rotate
        PF.step_fx(b)
        self.assertEqual(b.cur[30], [0, 0, 0, 3, 3, 3, 1, 1, 1, 2, 2, 2])
        self.assertEqual(b.fx[30 * 8 + 6], 0)                 # kind 3 keeps no clock

    def test_blend_and_end(self):
        b = _bank(2)
        b.base[30] = [0, 0, 0, 0, 0, 0]
        PF.fx_set(b, 30, 1, 0xff0000, 255, 1, 0, 1, False, 0)
        PF.step_fx(b)                                          # clock 0: s = 0
        self.assertEqual(b.cur[30][3:], [0, 0, 0])
        PF.step_fx(b)                                          # clock 1 of 1: s = 255 → the colour
        self.assertEqual(b.cur[30][3:], [255, 0, 0])
        self.assertEqual(b.fx[30 * 8], 0)                      # past the frames: cleared

    def test_tint_starts_nine_bytes_per_entry(self):
        b = _bank(4)
        b.base[30] = [90] * 12
        PF.tint(b, 30, 0xffffff, 0, 1, 0)                      # first entry 1 → byte 9 (entry 3)
        self.assertEqual(b.cur[30][3:9], [10 * i % 256 for i in range(3, 9)])   # entries 1, 2 kept
        self.assertEqual(b.cur[30][9:], [90, 90, 90])


class TestPaletteOps(unittest.TestCase):
    def _sel(self, **kw):
        charas = [[k, -1] + [0] * 16 + [0] for k in range(32)]
        charas[5][1], charas[5][18] = 3, 2048                  # an active chara with picture 3
        return PF.Selection(charas, kw.get('sheets', [-1, -1]), [0] * 50)

    def test_select_and_refresh(self):
        b = _bank(2, slot=27 + 3)
        sel = self._sel(sheets=[7, -1])
        frame = [0] * 17
        # 0x27: mode 6 (colour), black, 4 frames, 2 legs, kind 0, mask 3 (charas + sheets), wait
        PF.run_op(b, sel, bytes([0x27, 6, 0, 0, 0, 4, 2, 0, 3, 1, 0]), frame)
        self.assertEqual(sel.slots(), [30, 59])
        self.assertEqual(sel.refresh, (4 + 1) * 2)
        self.assertEqual(frame[11:14], [1, 13, 30])            # wait kind 13 on the first slot

    def test_legs_zero_never_waits(self):
        b = _bank(2, slot=30)
        sel = self._sel()
        frame = [0] * 17
        PF.run_op(b, sel, bytes([0x27, 6, 0, 0, 0, 4, 0, 0, 2, 1, 0]), frame)
        self.assertEqual(frame[11], 0)

    def test_missing_chara_throws(self):
        with self.assertRaises(FS.JavaNull):
            self._sel().select(1, 99)

    def test_keep_shown_needs_a_palette(self):
        b = PF.Bank()
        sel = self._sel()
        with self.assertRaises(FS.JavaNull):
            PF.run_op(b, sel, bytes([0x29, 0, 2]), [0] * 17)    # slot 30 selected, no palettes


class TestTransitions(unittest.TestCase):
    def test_shutter_then_open(self):
        t = FF.Transition()
        FF.start_transition(t, 3, 0, 1)                         # close: shutter 8, open: white 6
        self.assertEqual((t.on, t.back), (True, 1))
        runs = [FF.step_transition(t) for _ in range(8)]
        self.assertEqual(runs, [False] * 8)                     # the mode stands still
        self.assertEqual((t.phase, t.asked), (1, 3))            # the mode asked for at frame 8
        FF.step_transition(t)                                   # leg 1 starts, back buffer again
        self.assertEqual((t.leg, t.count, t.back), (1, 0, 1))
        for _ in range(6):
            FF.step_transition(t)
        self.assertTrue(FF.step_transition(t))                  # over: the update runs
        self.assertFalse(t.on)

    def test_three_three_switches_at_once(self):
        t = FF.Transition()
        FF.start_transition(t, 4, 3, 3)
        self.assertEqual((t.on, t.asked, t.force), (False, 4, True))

    def test_overlay_shows_the_still(self):
        t = FF.Transition(on=True, leg=0, phase=0, kinds=[2, 3], count=3)
        q = DQ.DrawQueue()
        FF.draw_transition_overlay(t, q, (0, 0))
        # buffer 2 at the origin, then a black fill at 3·255/6 = 127
        self.assertEqual(q.view(), [[0, 1, 2, 0, 0], [5, 11, 0, 0, 240, 320, DQ.argb(0, 0, 0, 127)]])


class TestCapture(unittest.TestCase):
    def test_next_mode(self):
        fx = FS.FieldFx(enc=[0, 7, 15, 0, 0, 0])               # flag 1 off: nothing drawn
        rec = DQ.Recorder()
        s = FF.Scene(far=[0] * 12, far_pics=[None] * 3, far_on=False, clear=0, const=b'\0' * 256,
                     exists=lambda n: True, wd=None, sc=[0] * 24)
        self.assertEqual(FF.capture(s, fx, [0] * 32, rec), 0x40001)
        self.assertEqual((fx.enc[1], rec.calls), (0, []))
        fx.enc[2] = 0
        self.assertEqual(FF.capture(s, fx, [0] * 32, rec), 0x40002)

    def test_view_resources(self):
        r = FF.view_resources(1, [5, -1], [3] + [-1] * 31)
        self.assertEqual((r['ground_tex'], r['chara_tex'][:2], r['sheet_slots']), ([True, False], [True, False], [False, False]))
        r = FF.view_resources(0, [5, -1], [3] + [-1] * 31)
        self.assertEqual((r['sheet_slots'], r['chara_slots'][:2], r['sheet_view']), ([True, False], [True, False], [0, None]))
        self.assertEqual((FF.request_view(1), FF.request_view(0)), (0, 1))


class TestQueue(unittest.TestCase):
    def test_full_queue_moves_the_first_entry(self):
        q = DQ.DrawQueue()
        q.clip(5, 6, 7, 8, 3)
        for _ in range(DQ.N_ENTRIES + 4):            # the extra ones are dropped
            q.clip(0, 0, 1, 1, 0)
        self.assertEqual(len(q.entries), DQ.N_ENTRIES)
        rec = DQ.Recorder()
        q.flush(rec, 'target', screen=False)
        self.assertEqual(rec.calls[-1], ['target', 'setClip', -1, 6, 7, 8])     # x: the end marker
        q.clip(5, 6, 7, 8, 3)
        q.flush(rec, 'target', screen=False)
        self.assertEqual(rec.calls[-1], ['target', 'setClip', 5, 6, 7, 8])


class TestFixture(unittest.TestCase):
    def test_replay(self):
        if not os.path.isfile(FIX):
            self.skipTest('fixture missing')
        with open(FIX, encoding='utf-8') as fh:
            d = json.load(fh)
        self.assertEqual(d['schema'], SV.SCHEMA)
        fams = {}
        for vec in d['vectors']:
            ok, got = SV.replay(vec)
            self.assertTrue(ok, (vec['family'], str(vec)[:300], str(got)[:300]))
            fams[vec['family']] = fams.get(vec['family'], 0) + 1
        self.assertEqual(set(fams), set(SV.FAMILIES))
        self.assertGreaterEqual(min(fams.values()), 50)
        # the edges: thrown exceptions, a palette program cut short, an overlay
        self.assertTrue(any(v['expect'].get('err') for v in d['vectors'] if v['family'] == 'ops'))
        self.assertTrue(any('err' in v['expect']['ret'] for v in d['vectors'] if v['family'] == 'palette'))
        self.assertTrue(any('overlay' in v['expect'] for v in d['vectors'] if v['family'] == 'transition'))
        q = [v for v in d['vectors'] if v['family'] == 'queue']
        self.assertTrue(any(v.get('view_only') for v in q))
        self.assertTrue(any(len(v['expect']['queue']) == DQ.N_ENTRIES and 'list' in v['expect'] for v in q))


# =========================================================================== live
@unittest.skipUnless(os.environ.get('FFL_JVM_TESTS') == '1', 'set FFL_JVM_TESTS=1 (needs Java + the jar)')
class TestLiveOracle(unittest.TestCase):
    def test_parts(self):
        parts = ('queue,ops,update,draw,encount,far,layers,charas,world,boards,update3d,palette,frame,'
                 'capture,transition,view,text,fieldtext')
        r = subprocess.run([sys.executable, os.path.join(PY, 'tools', 'mobile_screen_oracle.py'), '--part', parts,
                            '--n', '20'], capture_output=True, text=True, timeout=3600)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
