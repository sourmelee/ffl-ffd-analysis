"""Tests for the field HUD and touch input (0.38.0).  Android: ``ffd.menus.touch`` (the touch
panel, ``MenuItem`` / ``JobsMenuButton`` touches, ``MenuWidget::Update``), ``ffd.menus.slide_pad``
(``JobsMenuSlidePad``), ``ffd.field.hud`` (``FieldSceneInit``'s widget, the script buttons, the
resets, ``MoveMainProcess``'s touch block); replay ``ffd.menus.hud_vectors`` and the event
oracle's ``ftouch`` frames.  Mobile: ``ffd.mobile.soft_keys``.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/menu_text.md §7 and maps.md "The field HUD";
* vectors   — tests/fixtures/hud_vectors.json (synthetic widgets, touch states and FieldClass
              HUDs and what the original ARM routines did, tools/hud_oracle.py),
              tests/fixtures/field_ftouch_vectors.json (whole field frames with the touch block
              live, tools/event_oracle.py --family ftouch) and
              tests/fixtures/mobile_softkey_vectors.json (synthetic states written into the user's
              jar, tools/mobile_screen_oracle.py --part softkeys --softkeys-export; ids only);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so / Java + the jar.
"""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.field import hud as HU  # noqa: E402
from ffd.menus import hud_vectors as HV  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.menus import slide_pad as SP  # noqa: E402
from ffd.menus import touch as TC  # noqa: E402
from ffd.menus import widgets as W  # noqa: E402
from ffd.mobile import soft_keys as SK  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'hud_vectors.json')
FFIX = os.path.join(HERE, 'fixtures', 'field_ftouch_vectors.json')
MFIX = os.path.join(HERE, 'fixtures', 'mobile_softkey_vectors.json')
GC = M.GC_BASE


def _world():
    mem = M.Mem()
    mem.map(GC, 0x50000)
    mem.w32(GC + SP.GC_FPS, 30)
    heap = HU.Heap(mem, 0x5400_0000, 0x40000)
    ti = heap.new(TC.T_SIZE)
    mem.wf32(ti + TC.T_SCALE, 1.0)
    mem.wf32(ti + TC.T_SCALE + 4, 1.0)
    t = TC.Touch(mem, ti, GC)
    pad = SP.SlidePad(t, lambda: (-64.0, -64.0, 128.0, 128.0))
    return mem, heap, t, pad


def _touch(mem, ti, down=0, held=0, up=0, x=0.0, y=0.0):
    for off, v in ((TC.T_DOWN, down), (TC.T_HELD, held), (TC.T_UP, up)):
        mem.w8(ti + off, v)
    mem.wf32(ti + TC.T_POS, x)
    mem.wf32(ti + TC.T_POS + 4, y)


class _Game:
    """System strings for FieldSceneInit's labels."""

    def __init__(self, mem, heap, strings):
        self.mem, self.ptr = mem, {}
        for k, s in strings.items():
            p = heap.new(len(s) + 1)
            mem.write(p, s + b'\0')
            self.ptr[k] = p

    def sysmes(self, i):
        return self.ptr[i]


def _hud(width=lambda s: 8 * len(s)):
    mem, heap, t, pad = _world()
    fc = heap.new(0x10000)
    hud = HU.FieldHud(t, heap, fc, None, width)
    hud.sysmes = lambda i: {HU.SYS_SAVE: b'Save', HU.SYS_MENU: b'Menu'}[i]
    hud.scene_init()
    return mem, t, pad, hud


# ============================================================================ Android
class TestTouch(unittest.TestCase):
    def test_position(self):
        """``GetPosition``: (raw − offset) · scale."""
        mem, heap, t, _pad = _world()
        mem.wf32(t.ti + TC.T_OFF, 10.0)
        mem.wf32(t.ti + TC.T_SCALE, 2.0)
        mem.wf32(t.ti + TC.T_POS, 15.0)
        self.assertEqual(TC.position(mem, t.ti)[0], 10.0)

    def test_last_added_first_and_release(self):
        """The topmost (last added) button under the touch takes it; released on, it reserves its
        sound and sets the result (1, id, 0)."""
        mem, t, pad, hud = _hud()
        w = mem.u64(hud.fc + HU.WIDGET)
        save = mem.u64(hud.fc + HU.SAVE_BTN)
        mem.w16(save + TC.I_SHOWN, 0x101)
        x, y = mem.f32(save + TC.I_X) + 5, mem.f32(save + TC.I_Y) + 5
        _touch(mem, t.ti, down=1, held=1, x=x, y=y)
        t.update(w)
        self.assertEqual(mem.u64(w + TC.W_ACTIVE), save)
        _touch(mem, t.ti, up=1, x=x, y=y)
        t.update(w)
        self.assertEqual([mem.s32(w + TC.W_RESULT + 4 * k) for k in range(3)], [1, 3, 0])
        self.assertEqual(mem.s32(GC + TC.GC_SOUND + 0x14), 1)

    def test_pad_takes_touches_elsewhere(self):
        mem, t, pad, hud = _hud()
        w = mem.u64(hud.fc + HU.WIDGET)
        _touch(mem, t.ti, down=1, held=1, x=100.0, y=300.0)
        t.update(w)
        p = mem.u64(hud.fc + HU.PAD)
        self.assertEqual(mem.u64(w + TC.W_ACTIVE), p)
        self.assertEqual((mem.f32(p + SP.P_CX), mem.f32(p + SP.P_CY)), (100.0, 300.0))


class TestSlidePad(unittest.TestCase):
    def test_degrees(self):
        """Clockwise from straight down, rounded up: down 0, right 90, up 180, left 270."""
        self.assertEqual([SP.degrees(*v) for v in ((0.0, 1.0), (1.0, 0.0), (0.0, -1.0), (-1.0, 0.0))],
                         [0, 90, 180, 270])

    def test_direction(self):
        mem, heap, t, pad = _world()
        p = heap.new(0xc0)
        mem.w64(p, W.CLASS_TAGS['JobsMenuSlidePad'])
        mem.w8(p + TC.I_ACTIVE, 1)
        mem.w8(p + SP.P_HELD, 1)
        mem.wf32(p + SP.P_RATIO, 1.0)
        mem.wf32(p + SP.P_CX, 100.0)
        mem.wf32(p + SP.P_CY, 100.0)
        for (dx, dy), d in (((30.0, 0.0), SP.RIGHT), ((0.0, 30.0), SP.DOWN), ((-30.0, 1.0), SP.LEFT),
                            ((0.0, -30.0), SP.UP), ((5.0, 0.0), 0)):   # 5 < 128 / 16
            mem.wf32(p + TC.I_CUR, 100.0 + dx)
            mem.wf32(p + TC.I_CUR + 4, 100.0 + dy)
            self.assertEqual(pad.calc_dir(p), d, (dx, dy))
        mem.wf32(p + TC.I_CUR, 120.0)
        mem.wf32(p + TC.I_CUR + 4, 120.0)
        self.assertEqual(pad.calc_sub_dir(p), SP.RIGHT | SP.DOWN)

    def test_fixed_pad(self):
        """Type 2: the pad at (min(w, h)/2 − 4, 384 − that), always shown."""
        mem, heap, t, pad = _world()
        mem.w32(GC + SP.GC_PAD_TYPE, 2)
        p = heap.new(0xc0)
        mem.w64(p, W.CLASS_TAGS['JobsMenuSlidePad'])
        pad.update(p)
        self.assertEqual((mem.f32(p + SP.P_CX), mem.f32(p + SP.P_CY), mem.u8(p + SP.P_SHOWN)), (60.0, 324.0, 1))


class TestFieldHud(unittest.TestCase):
    def test_scene_init(self):
        """The pad, then save (id 3) and menu (id 2), both hidden at alpha 200."""
        mem, t, pad, hud = _hud()
        d = HU.dump(mem, hud.fc, lambda it: W.TAG_CLASS[mem.u64(it)])
        self.assertEqual([it[0] for it in d['items']], ['JobsMenuSlidePad', 'JobsMenuButton', 'JobsMenuButton'])
        self.assertEqual((d['pad'], d['save'], d['menu']), (0, 1, 2))
        save = mem.u64(hud.fc + HU.SAVE_BTN)
        self.assertEqual((mem.f32(save + TC.I_X), mem.f32(save + TC.I_W)), (436.0, 96.0))   # a narrow label
        self.assertEqual(d['words'][:2], [5, 1])

    def test_script_buttons(self):
        mem, t, pad, hud = _hud()
        hud.init_script_buttons()
        hud.add_script_button(7, b'Talk', 10, 10, 100, 40, True, False)
        hud.add_script_button(7, b'Again', 20, 10, 100, 40, False, True)     # moves and relabels
        hud.add_script_button(2, b'Two', 10, 60, 100, 40, False, False)
        self.assertEqual([mem.s32(hud.fc + HU.SB_IDS + 4 * k) for k in range(3)], [7, 2, -1])
        b = mem.u64(hud.fc + HU.SB_ITEMS)
        self.assertEqual((mem.s32(b + W.I_ID), mem.cstr(mem.u64(b + 0x78))), (0x10007, b'Again'))
        self.assertFalse(hud.is_select_push_enabled())
        hud.remove_script_button(7)
        self.assertEqual(mem.s32(hud.fc + HU.SB_IDS), -1)


class TestFrameTouch(unittest.TestCase):
    def test_buttons(self):
        t = HU.FrameTouch(result=(1, 2))
        HU.touch_main(t, [])
        self.assertEqual(t.trigger, HU.KEY_MENU)
        t = HU.FrameTouch(result=(1, 1), tap=True)
        HU.touch_main(t, [])
        self.assertEqual((t.keys, t.trigger), (HU.KEY_SELECT, HU.KEY_SELECT))

    def test_pad_direction(self):
        """Right with a down-right diagonal: right held and triggered, plus down."""
        t = HU.FrameTouch(dir=8, sub=10, length=0.5, tap=True)
        hooks = []
        HU.touch_main(t, hooks)
        self.assertEqual(t.keys, 0x40000 | 0x80000)
        self.assertEqual(t.trigger, t.keys)
        t = HU.FrameTouch(dir=8, length=0.04)                            # under 0.05: nothing
        HU.touch_main(t, [])
        self.assertEqual(t.keys, 0)


@unittest.skipUnless(os.path.isfile(FIX), 'hud_vectors.json not exported')
class TestVectors(unittest.TestCase):
    def test_replay(self):
        with open(FIX) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], HV.SCHEMA)
        self.assertEqual({v['case'] for v in doc['vectors']}, set(HV.FAMILIES))
        for i, vec in enumerate(doc['vectors']):
            ok, got = HV.replay(vec)
            self.assertTrue(ok, f"vector {i} ({vec['case']})")


@unittest.skipUnless(os.path.isfile(FFIX), 'field_ftouch_vectors.json not exported')
class TestFrameVectors(unittest.TestCase):
    def test_replay(self):
        import event_oracle as EO
        with open(FFIX) as fh:
            doc = json.load(fh)
        for v in doc['vectors']:
            self.assertEqual(EO._diff(v['expect'], EO.model_frame(v['state'])), [])


# ============================================================================ Mobile
class TestMobile(unittest.TestCase):
    def test_field_request(self):
        self.assertEqual(SK.field_request(3, 0x20000, 1, True, False, False), (0, 4, True))
        self.assertEqual(SK.field_request(3, 0x20000, 0, True, True, False), (0, 0, False))
        self.assertIsNone(SK.field_request(3, 0x30000, 1, True, True, True))
        self.assertIsNone(SK.field_request(2, 0x20000, 1, True, True, True))

    def test_latch_only_changes(self):
        self.assertEqual(SK.latch([6, 4], [6, 1]), ([[1, 4]], [6, 4]))
        self.assertEqual(SK.latch([-1, -1], [6, 1]), ([], [6, 1]))

    def test_volume(self):
        """The left soft key steps the volume (wrapping) and saves it 15 frames later."""
        req, vol, delay, saved = SK.sound_label(True, 3, 0, True)
        self.assertEqual((req, vol, delay, saved), ((5, -1), 0, 14, False))
        self.assertEqual(SK.sound_label(False, 0, 1, False)[2:], (0, True))


@unittest.skipUnless(os.path.isfile(MFIX), 'mobile_softkey_vectors.json not exported')
class TestMobileVectors(unittest.TestCase):
    def test_replay(self):
        with open(MFIX) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], SK.SCHEMA)
        for i, vec in enumerate(doc['vectors']):
            ok, got = SK.replay(vec)
            self.assertTrue(ok, f"vector {i} ({vec['family']})")


def _have_arm():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
        import capstone  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


def _have_jvm():
    from ffd.mobile import jvm as MJ
    return MJ.available()


@unittest.skipUnless(_have_arm(), 'needs unicorn + pyelftools + capstone + libjniproxy.so')
class TestOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'hud_oracle.py'), '--so', SO, 'diff',
                            '--n', '3', '--seed', 'unittest'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_frames(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'event_oracle.py'), 'diff', '--family',
                            'ftouch', '--n', '6', '--seed', '7'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


@unittest.skipUnless(_have_jvm(), "needs Java + the user's FFL Mobile jar")
class TestMobileOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'mobile_screen_oracle.py'), '--part',
                            'softkeys', '--n', '20', '--seed', '4243'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
