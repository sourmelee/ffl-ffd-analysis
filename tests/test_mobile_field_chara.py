"""Tests for ``ffd.mobile.field_chara`` — FFL Mobile field charas (boot §19 animation records,
§20 motion sets, the animation ids the field picks, the frames a chara draws).

Tiers:

* **synthetic** (always): hand-worked animation ids / motion sets / sections / a drawn frame,
  and the jar-recorded fixture ``tests/fixtures/mobile_field_chara_vectors.json`` (synthetic
  charas, motion tables, records and sheets; outputs recorded from the original jar under the
  JVM oracle, ``tools/mobile_oracle.py fieldchr --export``);
* **retail** (the user's own chapter scratchpads): §19 / §20 of every chapter, record 1 = the
  party template, every chara_set member names a live record;
* **live** (``FFL_JVM_TESTS=1`` + Java + the jar): a short ``fieldchr`` run against the jar.
"""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.mobile import field_chara as FC  # noqa: E402
from ffd.mobile import vectors as V  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'mobile_field_chara_vectors.json')
#: boot §20 as every retail chapter ships it: head 00 02, set 0 (people), set 1 (one-pose objects)
RETAIL_MOTIONS = bytes.fromhex('0002' '000105090d' '00010203' '0001010101' '00000000')
INT_MIN, INT_MAX = -2 ** 31, 2 ** 31 - 1


def _chara(**words):
    ch = [0] * 50
    for k, v in words.items():
        ch[getattr(FC, 'W_' + k.upper())] = v
    return ch


# ====================================================================== synthetic
class TestAnimIds(unittest.TestCase):
    def test_direction_and_pose(self):
        # id 0, then fours: 1-4 stand up/down/left/right, 5-8 walk, ...
        self.assertEqual([FC.direction(a) for a in range(10)], [0, 0, 1, 2, 3, 0, 1, 2, 3, 0])
        self.assertEqual([FC.pose(a) for a in range(10)], [0, 1, 1, 1, 1, 5, 5, 5, 5, 9])
        self.assertEqual(FC.direction(-5), 0)
        self.assertEqual(FC.pose(-5), -5)
        # int arithmetic: MIN - 1 wraps to MAX (> 0), MAX % 4 = 3
        self.assertEqual(FC.direction(INT_MIN), 3)
        self.assertEqual(FC.pose(INT_MIN), INT_MAX - 2)
        self.assertEqual(FC.direction(INT_MAX), 2)
        self.assertEqual(FC.anim_of(5, FC.direction(8)), 8)

    def test_motion_sets(self):
        self.assertEqual(FC.motion_sets(RETAIL_MOTIONS),
                         [((0, 1, 5, 9, 13), (0, 1, 2, 3)), ((0, 1, 1, 1, 1), (0, 0, 0, 0))])

    def test_action_anim_people(self):
        t = RETAIL_MOTIONS
        # walk (action 2, kind 2) right: set base 5 + offset 3
        self.assertEqual(FC.action_anim(_chara(action=2, set=0, dir=3), t), 8)
        # face / turn (action 1, kind 1): the initial animation's pose + the direction offset
        self.assertEqual(FC.action_anim(_chara(action=1, set=0, dir=2, init=2), t), 3)
        self.assertEqual(FC.action_base(_chara(action=1, init=14), t), 13)
        # action 6 (kind 3): base 9, facing up
        self.assertEqual(FC.action_anim(_chara(action=6, set=0, dir=0), t), 9)
        # action 5 (kind 4): base 13 + word 32
        self.assertEqual(FC.action_anim(_chara(action=5, set=0, arg=2, dir=3), t), 15)
        # action 9 (kind 5): word 45 as it is
        self.assertEqual(FC.action_anim(_chara(action=9, fixed=40, dir=3), t), 40)
        self.assertEqual(FC.direction_offset(_chara(action=0, dir=3), t), 0)

    def test_action_anim_objects(self):
        # set 1: every kind's base 1, no direction offsets
        for action in (2, 6, 7, 8):
            self.assertEqual(FC.action_anim(_chara(action=action, set=1, dir=3), RETAIL_MOTIONS), 1)

    def test_out_of_range(self):
        with self.assertRaises(IndexError):            # set 5 of a two-set table
            FC.direction_offset(_chara(action=2, set=5), RETAIL_MOTIONS)
        with self.assertRaises(IndexError):            # field_321 has 10 entries
            FC.direction_offset(_chara(action=10), RETAIL_MOTIONS)
        with self.assertRaises(IndexError):
            FC.direction_offset(_chara(action=2, set=-1), RETAIL_MOTIONS)


class TestRecords(unittest.TestCase):
    def setUp(self):
        a = FC.build_record([(0, 0, 2, 2), (2, 0, 2, 2)],
                            [{'loop': (0, 1), 'frames': [(2, [('s', 0, -1, -2, 0, 255)]),
                                                         (2, [('s', 1, -1, -2, 1, 255)])]}])
        b = FC.build_record([(0, 2, 4, 2)], [{'frames': [(1, [('s', 0, 0, 0, 0, 255)])]}] * 3)
        self.sec = FC.build_section([a, b'', b])
        self.a, self.b = a, b

    def test_toc(self):
        # three entries + the terminal one; the empty entry 1 is entry 2's blob
        self.assertEqual(FC.record_count(self.sec), 4)
        self.assertEqual([k for k, _o in FC.records(self.sec)], [0, 2])
        self.assertEqual(FC.record_offset(self.sec, 1), FC.record_offset(self.sec, 2))
        self.assertEqual(FC.record_offset(self.sec, 3), len(self.sec))
        self.assertEqual(len(FC.parse_record(self.sec, 0).anims), 1)
        self.assertEqual(len(FC.parse_record(self.sec, 1).anims), 3)
        for k in (-1, 100, 2 ** 29):
            with self.assertRaises(IndexError):
                FC.record_offset(self.sec, k)
        self.assertEqual(FC.record_offset(self.sec, 2 ** 30), FC.record_offset(self.sec, 0))   # k << 2 wraps

    def _sheet(self):
        from PIL import Image
        im = Image.new('RGBA', (4, 4), (0, 0, 0, 0))
        im.putpixel((0, 0), (255, 0, 0, 255))      # sprite 0's top-left
        im.putpixel((3, 1), (0, 0, 255, 255))      # sprite 1's bottom-right
        return im

    def test_frames(self):
        img = self._sheet()
        p = FC.picture(self.sec, 0, 30, anim=0, speed=16)
        px = FC.draw(p, lambda s: img if s == 30 else None, 10, 20).px
        self.assertEqual(tuple(px[18, 9]), (255, 0, 0))         # anchor (10, 20) + (-1, -2)
        self.assertEqual(tuple(px[19, 10]), (255, 255, 255))
        for _ in range(3):                                      # duration 2 shows for 3 ticks
            p.tick()
        px = FC.draw(p, lambda s: img if s == 30 else None, 10, 20).px
        self.assertEqual(tuple(px[19, 9]), (0, 0, 255))         # sprite 1 mirrored (attr 1)
        self.assertEqual(tuple(px[18, 9]), (255, 255, 255))

    def test_chara_picture(self):
        img = self._sheet()
        const = bytes(range(100))
        ch = _chara(record=0, sheet=3, anim=0, speed=2)
        p = FC.chara_picture(self.sec, ch, const)
        self.assertEqual(p.slots[0], 30)                       # sheet slot 3 -> image slot 27 + 3
        self.assertEqual(p.speed, 75)                          # field_constant[73 + 2]
        px = FC.draw(p, lambda s: img if s == 30 else None, 10, 20).px
        self.assertEqual(tuple(px[18, 9]), (255, 0, 0))
        with self.assertRaises(IndexError):
            FC.chara_picture(self.sec, _chara(speed=27), const)


class TestFixture(unittest.TestCase):
    def test_replay(self):
        if not os.path.isfile(FIX):
            self.skipTest('fixture missing')
        with open(FIX, encoding='utf-8') as fh:
            d = json.load(fh)
        self.assertEqual(d['schema'], 'fforacle.mobile.field_chara/1')
        cases = {}
        for vec in d['vectors']:
            ok, got = V.replay(vec)
            self.assertTrue(ok, (vec['case'], got))
            cases[vec['case']] = cases.get(vec['case'], 0) + 1
        self.assertEqual(set(cases), {'ids', 'draw', 'action'})
        self.assertGreaterEqual(min(cases.values()), 100)
        # both draw paths, AIOOBE cases and the int-wrap edge are covered
        self.assertTrue(any('chara' in v for v in d['vectors'] if v['case'] == 'draw'))
        self.assertTrue(any('chara' not in v for v in d['vectors'] if v['case'] == 'draw'))
        self.assertTrue(any(v['expect']['offset'] == 'AIOOBE' for v in d['vectors'] if v['case'] == 'ids'))
        self.assertTrue(any(v['anim'] == INT_MIN for v in d['vectors'] if v['case'] == 'ids'))


# ========================================================================= retail
def _scratchpads():
    from ffd.services.mobile import scratchpads
    sps = [p for p in scratchpads() if 'Online' not in os.path.basename(p)]
    if not sps:
        raise unittest.SkipTest('no Mobile scratchpads (<project>/Mobile/Scratchpads or $FFL_MOBILE_SP)')
    return sps


class TestRetail(unittest.TestCase):
    def test_sections(self):
        from ffd.containers.sp import parse_sp
        past = set()
        for p in _scratchpads():
            files = parse_sp(p)
            boot = files['boot_data.dat']
            self.assertEqual(FC.motion_table(boot), RETAIL_MOTIONS, p)
            sec = FC.anim_section(boot)
            n = FC.record_count(sec)
            self.assertEqual(FC.record_offset(sec, n - 1), len(sec), p)     # the terminal entry
            r1 = FC.parse_record(sec, 1)                                    # the party template
            self.assertEqual(len(r1.sprites), 25, p)
            self.assertIn(len(r1.anims), (52, 53), p)
            live = {k for k, _o in FC.records(sec)}
            for u in FC.chara_set_users(files['chara_set.dat']):
                if u['record'] >= n:
                    past.add((os.path.basename(p), u['id'], u['record']))
                else:
                    self.assertIn(u['record'], live, (p, u))
        # Chapter 4's chara_set gives member 16 the Gladiator Hall record 38, past its own §19
        self.assertLessEqual(past, {('Chapter4.sp', 16, 38)})


# =========================================================================== live
@unittest.skipUnless(os.environ.get('FFL_JVM_TESTS') == '1', 'set FFL_JVM_TESTS=1 (needs Java + the jar)')
class TestLiveOracle(unittest.TestCase):
    def test_fieldchr(self):
        r = subprocess.run([sys.executable, os.path.join(PY, 'tools', 'mobile_oracle.py'), 'fieldchr',
                            '--sp', 'Chapter3', '--n', '40', '--maps', '2', '--part', 'ids,draw,action'],
                           capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
