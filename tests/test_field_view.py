"""Tests for the field's view, backdrop, screen effects and frame (``ffd.field.field_view``,
``backdrop``, ``screen_draw``, ``field_frame``, ``ffd.effects.obj_draw``; replay
``ffd.field.view_vectors``).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/maps.md "Over the screen" (worked out by
              hand, not by running the model), on a recording graphics stand-in;
* vectors   — tests/fixtures/field_view_vectors.json: synthetic FieldClass words, constants,
              controllers and graphics states, and what the ORIGINAL ARM64 routines did with
              them (tools/fieldview_oracle.py); the ones marked ``sine`` replay only with the
              sine table of a libjniproxy.so (FFD_LIBJNIPROXY=...);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so.
"""

import json
import os
import struct
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.field import field_view as FV  # noqa: E402
from ffd.field import screen_draw as SD  # noqa: E402
from ffd.field import view_vectors as VV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'field_view_vectors.json')


class Rec:
    """A graphics stand-in that records the fills (colour register, rectangle, corners)."""

    def __init__(self):
        self.colour, self.calls = 0, []

    def fill_rect(self, x, y, w, h):
        self.calls.append(('rect', self.colour, x, y, w, h))

    def fill_rect_c(self, x, y, w, h, *corners):
        self.calls.append(('rect4', x, y, w, h) + corners)

    def fill_circle_c(self, x, y, r, outer, inner, n):
        self.calls.append(('circle', x, y, round(r, 3), outer, inner, n))


def _ss():
    g = Rec()
    return SD.ScreenState(g), g


class Wipes(unittest.TestCase):
    def test_black_and_white(self):
        ss, g = _ss()
        SD.draw_wipe(ss, g, 2, 3, 6, True)             # t = 3: alpha 3·255/6 = 127
        SD.draw_wipe(ss, g, 1, 1, 6, False)            # t = 6 − 1 = 5: 212, over white
        self.assertEqual(g.calls, [('rect', 127, 0, 0, 640, 384), ('rect', 0xFFFFFFD4, 0, 0, 640, 384)])
        self.assertEqual(ss.gc_colour, 0xFFFFFFD4)

    def test_band_closed(self):
        ss, g = _ss()
        SD.draw_wipe(ss, g, 0, 10, 10, True)           # f = 268.8: i = 192, j = 192
        self.assertEqual(g.calls, [('rect4', 0, -1, 640, 194, 255, 255, 255, 255),
                                   ('rect4', 0, 191, 640, 78, 255, 255, 0, 0),
                                   ('rect4', 0, 191, 640, 194, 255, 255, 255, 255),
                                   ('rect4', 0, 114, 640, 78, 0, 0, 255, 255)])

    def test_band_open_draws_only_the_gradients(self):
        ss, g = _ss()
        SD.draw_wipe(ss, g, 0, 0, 10, True)            # f = 0: i = −76 (no top band), j = 460
        self.assertEqual(g.calls, [('rect4', 0, -77, 640, 78, 255, 255, 0, 0),
                                   ('rect4', 0, 382, 640, 78, 0, 0, 255, 255)])

    def test_unknown_kind(self):
        ss, g = _ss()
        SD.draw_wipe(ss, g, 3, 1, 2, True)
        self.assertEqual(g.calls, [])


class Fades(unittest.TestCase):
    def test_colour_fade_and_flash_mask(self):
        ss, g = _ss()
        rec = [1, 0, 0, 0, 0x11223380, 3, 4, 0xABCDEF01, 2]
        const = bytearray(0x100)
        const[0x69] = 1                                # 2 & 1 = 0: no flash
        SD.draw_fade(ss, g, rec, bytes(const))
        self.assertEqual(g.calls, [('rect', 0x11223360, 0, 0, 640, 384)])    # A·3/4 = 96
        const[0x69] = 2
        g.calls.clear()
        SD.draw_fade(ss, g, rec, bytes(const))
        self.assertEqual(g.calls[-1], ('rect', 0xABCDEF01, 0, 0, 640, 384))

    def test_wipe_mode(self):
        ss, g = _ss()
        SD.draw_fade(ss, g, [1, 0, 1, 3, 0, 2, 4, 0, 0], bytes(0x100))   # mode 3 → black, reverse
        self.assertEqual(g.calls, [('rect', 127, 0, 0, 640, 384)])          # t = 4 − 2 = 2 → 127

    def test_get_color(self):
        self.assertEqual(SD.get_color(0x12, 0x34, 0x56, 0x78), 0x12345678)


class Filter(unittest.TestCase):
    def _fw(self, kind, colour, s):
        fw = FV.FieldWords()
        fw.set_i(SD.FILTER_KIND, kind)
        fw.set_i(SD.FILTER_COLOUR, colour)
        fw.set_f(SD.FILTER_STRENGTH, s)
        return fw

    def test_curtains_doubled(self):
        g = Rec()
        SD.draw_screen_filter(self._fw(1, 0xff000080, 1.5), g)     # a = 1, b = 0.5 → k = 64
        c, rgb, c2 = 0xff000080, 0xff000000, 0xff000040
        self.assertEqual(g.calls, [('rect4', -1, -1, 322, 386, c, rgb, c, rgb),
                                   ('rect4', 319, -1, 322, 386, rgb, c, rgb, c),
                                   ('rect4', -1, -1, 322, 386, c2, rgb, c2, rgb),
                                   ('rect4', 319, -1, 322, 386, rgb, c2, rgb, c2)])

    def test_vignette(self):
        g = Rec()
        SD.draw_screen_filter(self._fw(2, 0x00ff00ff, 0.5), g)     # a = 0.5 → alpha 127; b = 0
        self.assertEqual(g.calls, [('circle', 320, 192, 381.181, 0x00ff0000, 0x00ff007f, 16)])

    def test_off(self):
        g = Rec()
        SD.draw_screen_filter(self._fw(0, -1, 2.0), g)
        self.assertEqual(g.calls, [])


class Encounter(unittest.TestCase):
    def test_set_and_run(self):
        fw = FV.FieldWords()
        SD.set_encount_effect(fw, 2)                   # Thunder: 30 · 3 / 2 = 45 frames
        self.assertEqual([fw.i32(o) for o in (SD.ENC_KIND, SD.ENC_COUNT, SD.ENC_TIME, SD.ENC_FADE, SD.ENC_FLAGS)],
                         [2, 0, 45, 0, 15])
        for _ in range(44):
            SD.move_encount_effect(fw)
        self.assertTrue(SD.is_encount_effect_active(fw))
        SD.move_encount_effect(fw)
        self.assertFalse(SD.is_encount_effect_active(fw))
        SD.init_encount_effect_info(fw)
        self.assertEqual((fw.i32(SD.ENC_TIME), fw.i32(SD.ENC_FLAGS), fw.i32(SD.ENC_KIND)), (15, 8, 0))

    def test_names(self):
        self.assertEqual([SD.encount_effect_name(k) for k in (0, 1, 2, 3, 4, -1)],
                         ['White', 'Rotate', 'Thunder', 'Blur', 'empty', 'empty'])


def _sine():
    if not os.path.isfile(SO):
        return None
    try:
        from ffd.effects.keyframe import SineTable
        with open(SO, 'rb') as fh:
            return SineTable.from_so(fh.read())
    except Exception:                                  # noqa: BLE001
        return None


class Vectors(unittest.TestCase):
    def test_replay(self):
        if not os.path.isfile(FIX):
            self.skipTest('fixture missing')
        with open(FIX) as fh:
            d = json.load(fh)
        self.assertEqual(d['schema'], VV.SCHEMA)
        sine = _sine()
        fams, skipped = {}, 0
        for vec in d['vectors']:
            ok, got = VV.replay(vec, sine)
            if ok is None:
                skipped += 1
                continue
            self.assertTrue(ok, (vec['case'], str(vec['args'])[:200]))
            fams[vec['case']] = fams.get(vec['case'], 0) + 1
        self.assertEqual({v['case'] for v in d['vectors']}, set(VV.FAMILIES))
        if sine is not None:
            self.assertEqual(skipped, 0)
            self.assertEqual(set(fams), set(VV.FAMILIES))
        else:                                          # the families that need no sine table
            self.assertTrue({'mat44', 'wipe', 'fade', 'fills', 'encstate'} <= set(fams))


@unittest.skipUnless(os.path.isfile(SO), 'libjniproxy.so not found (FFD_LIBJNIPROXY)')
class Oracle(unittest.TestCase):
    def test_diff(self):
        try:
            import unicorn, elftools, capstone  # noqa: F401,E401
        except ImportError:
            self.skipTest('needs unicorn + pyelftools + capstone')
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'fieldview_oracle.py'), '--so', SO,
                            'diff', '--n', '8'], capture_output=True, text=True, timeout=3600)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
