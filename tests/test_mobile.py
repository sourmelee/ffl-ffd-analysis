"""Tests for ``ffd.mobile`` — the FFL Mobile (i-appli jar) preservation models.

Tiers:

* **synthetic** (always): the Java RNG, the field-VM data layer, the event / battle-script
  tables, text tags, shops, a hand-built map record, the Mobile <-> Android struct mapping,
  and the jar-recorded vector fixtures (``tests/fixtures/mobile_*_vectors.json``: synthetic
  inputs, outputs recorded from the original jar under the JVM oracle);
* **retail** (needs the user's own chapter scratchpads in ``<project>/Mobile/Scratchpads`` or
  ``$FFL_MOBILE_SP``): every table / map / script parses, the event layouts match every
  retail command, the battle-script decoder stays on instruction boundaries, the Workbench
  services, and the Mobile <-> Android differential shows only the known deltas;
* **live** (``FFL_JVM_TESTS=1`` + Java + ``<project>/Mobile/Final_Fantasy_Legends.jar``):
  small runs of the oracle families against the jar itself.
"""
import json
import os
import random
import struct
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.mobile import battle as B  # noqa: E402
from ffd.mobile import bsc as MB  # noqa: E402
from ffd.mobile import events as EV  # noqa: E402
from ffd.mobile import field_vm as FV  # noqa: E402
from ffd.mobile import maps as M  # noqa: E402
from ffd.mobile import shops as SH  # noqa: E402
from ffd.mobile import text as TX  # noqa: E402
from ffd.mobile import vectors as V  # noqa: E402
from ffd.mobile.rng import JavaRandom, rand  # noqa: E402

FIX = os.path.join(HERE, 'fixtures')


def _fixture(name):
    p = os.path.join(FIX, name)
    if not os.path.isfile(p):
        raise unittest.SkipTest(f'{name} missing')
    with open(p, encoding='utf-8') as fh:
        return json.load(fh)


# ====================================================================== synthetic
class TestRng(unittest.TestCase):
    def test_java_random(self):
        r = JavaRandom(0)
        self.assertEqual(r.next_int(), -1155484576)          # java.util.Random(0).nextInt()
        self.assertEqual(r.next_int(), -723955400)
        self.assertEqual(r.draws, 2)

    def test_rand_zero_draws_nothing(self):
        r = JavaRandom(5)
        self.assertEqual(rand(r, 0), 0)
        self.assertEqual(r.draws, 0)

    def test_rand_vectors(self):
        doc = _fixture('mobile_rand_vectors.json')
        for case in doc['cases']:
            r = JavaRandom(case['seed'])
            got = [rand(r, n) for n in case['n']]
            self.assertEqual((got, r.draws), (case['values'], case['draws']), case)


class TestVectors(unittest.TestCase):
    def test_battle(self):
        doc = _fixture('mobile_battle_vectors.json')
        self.assertGreater(len(doc['vectors']), 50)
        for k, v in enumerate(doc['vectors']):
            self.assertTrue(V.check_battle(v), f"vector {k} ({v['kind']})")

    def test_fieldvm(self):
        doc = _fixture('mobile_fieldvm_vectors.json')
        self.assertGreater(len(doc['vectors']), 50)
        for k, v in enumerate(doc['vectors']):
            self.assertTrue(V.check_fieldvm(v), f"vector {k} op {v['op'][0]:#04x}")


class TestFieldVM(unittest.TestCase):
    def test_calculate(self):
        self.assertEqual(FV.calculate(7, 4, 2), 3)
        self.assertEqual(FV.calculate(-7, 4, 2), -3)               # Java truncation
        self.assertEqual(FV.calculate(-7, 5, 2), -1)
        self.assertEqual(FV.calculate(5, 4, 0), 0)                 # / 0 -> 0
        self.assertEqual(FV.calculate(-2 ** 31, 4, -1), -2 ** 31)  # Java wraps
        self.assertEqual(FV.calculate(2 ** 31 - 1, 1, 1), -2 ** 31)
        self.assertEqual(FV.calculate(3, 9, 4), 0)                 # unknown op

    def test_check(self):
        self.assertTrue(FV.check(2, 2, 1))
        self.assertTrue(FV.check(0, 7, 1))
        self.assertFalse(FV.check(0, 7, 0))
        self.assertTrue(FV.check(1, 8, 2))
        self.assertFalse(FV.check(1, 9, 1))

    def test_flags_and_bank5(self):
        f = FV.MField()
        f.set_flag(1, 40, True)
        self.assertEqual(f.flags[1][1], 1 << 8)
        self.assertEqual(f.flag(1, 40), 1)
        FV.reference_flag(f, 1, 40, 2)
        self.assertEqual(f.flag(1, 40), 0)
        f.set_flag(5, 33, True)                                    # bank 5: one word, n % 32
        self.assertEqual(f.g5_flags, 2)
        with self.assertRaises(IndexError):                        # Java bounds check
            f.flag(4, 32)
        f.set_var(5, 1, 7)
        self.assertEqual((f.get_var(5, 1), f.get_var(5, 2)), (7, 0))

    def test_references(self):
        f = FV.MField(JavaRandom(3))
        f.vars[2][4] = 9
        self.assertEqual(FV.get_reference(f, 0, 0, 0, 7), 7)       # constant table 0..9
        self.assertEqual(FV.get_reference(f, 3, 0, 2, 4), 9)
        self.assertEqual(FV.get_reference(f, 16, 2, 5, 1), 5 | 1 << 8 | 2 << 20)
        with self.assertRaises(IndexError):
            FV.get_reference(f, 0, 0, 0, 10)
        with self.assertRaises(NotImplementedError):
            FV.get_reference(f, 6, 0, 0, 0)

    def test_ops(self):
        f = FV.MField(JavaRandom(1))
        fr = [0] * 17
        FV.run_op(f, bytes([0x3f, 0x00, 0x10]), fr)
        self.assertEqual(fr[4:7], [1, 16, 0])
        # SetReferenceVariable: var[0][3] = 0 + imm 41 (target 9)
        op = bytes([0x03, 9, 0]) + struct.pack('>5h', 0, 3, 0, 0, 0) + struct.pack('>i', 41)
        FV.run_op(f, op, fr)
        self.assertEqual(f.vars[0][3], 41)
        # ScriptIf var[0][3] == 41 holds -> no jump request
        fr = [0] * 17
        op = bytes([0x3d, 0, 0, 3]) + struct.pack('>hhi', 0, 0, 3) + bytes([0, 9]) + \
            struct.pack('>hhi', 0, 0, 41) + struct.pack('>hh', 0, 77)
        FV.run_op(f, op, fr)
        self.assertEqual(fr[4:7], [0, 0, 0])
        op = op[:-4] + struct.pack('>hh', 1, 77)                   # != fails -> jump to 77
        FV.run_op(f, op, fr)
        self.assertEqual(fr[4:7], [0, 0, 77])
        f.gil, f.side, f.gil_max = [100, 5], 0, 999
        FV.run_op(f, bytes([0x07, 0]) + struct.pack('>i', 2000), fr)
        self.assertEqual(f.gil, [999, 5])


class TestTables(unittest.TestCase):
    def test_event_table(self):
        for op, row in EV.MOBILE_EVENT_OPCODES.items():
            self.assertEqual(len(row), 5, hex(op))
            self.assertNotIn(op, EV.MOBILE_NOOP_OPCODES)
        self.assertEqual(EV.describe(0x05)['name'], 'Nop05')
        self.assertEqual(EV.describe(0x96)['name'], 'Op96')
        self.assertEqual(EV.MOBILE_EVENT_OPCODES[0x00][2], 6)       # SetMessage: arg is u8 on Mobile

    def test_bsc_layout(self):
        sec = struct.pack('>1025I', *([4100] * 1025))
        body0 = sec + bytes(8) + bytes([0x1b, 1, 0, 3, 0, 50, 0, 0xff])     # EFFECT (6 operands), END_ACTION
        body1 = struct.pack('>1025I', *([4100] * 1025))
        raw = struct.pack('>3I', 12, 12 + len(body0), 12 + len(body0) + len(body1)) + body0 + body1
        self.assertTrue(MB.is_mobile_layout(raw))
        bsc = MB.parse(raw)
        self.assertEqual(sorted(bsc.records), [0, 1])
        pc = 16 + 4100 + 8
        ins = MB.decode_instruction(bsc.data, pc)
        self.assertEqual((ins.name, ins.length), ('EFFECT', 7))
        self.assertEqual(MB.decode_instruction(bsc.data, pc + 7).name, 'END_ACTION')
        self.assertEqual(MB.MOBILE_OPCODES[0x1b].length, 7)
        self.assertNotIn(0xf3, MB.MOBILE_OPCODES)

    def test_text_tags(self):
        names = {('cha', 2): 'Sol', ('tmp', 4): '2', ('ite', 7): 'Potion'}
        res = lambda t, n: names[(t, n)]                      # noqa: E731
        self.assertEqual(TX.expand('<cha2> got <ite7>!', res), 'Sol got Potion!')
        self.assertEqual(TX.expand('<cha<tmp4>>', res), 'Sol')
        raw = struct.pack('>h', 2) + struct.pack('>h', 2) + 'はい'.encode('cp932')[:2] + struct.pack('>h', 0)
        self.assertEqual(TX.parse_sysmes(raw), ['は', ''])

    def test_shops(self):
        op = bytes([0x4f, 1]) + struct.pack('>h', 13) + bytes(5) + bytes([2]) + struct.pack('>16h', 5, 9, *([3] * 14))
        self.assertEqual(SH.parse_shop(op), {'type': 1, 'title': 13, 'count': 2, 'ids': [5, 9] + [0] * 14})
        self.assertIsNone(SH.sell_price({'field_269': 8, 'field_259': 100}))
        self.assertEqual(SH.sell_price({'field_269': 16, 'field_259': 100}), 1)
        self.assertEqual(SH.sell_price({'field_269': 0, 'field_259': 101}), 50)
        self.assertEqual(SH.buy_quantity(1, 10, 95, 10, 1000), (4, 40))       # 99 - owned
        self.assertEqual(SH.buy_quantity(5, 10, 0, 100, 650), (6, 600))       # afford fallback

    def test_map_record(self):
        w, h = 4, 2
        name = 'テスト'.encode('cp932')
        hdr = bytearray(35)
        hdr[4] = 1
        hdr[5], hdr[6] = 3, 0xff                                  # one tileset
        hdr[9], hdr[10] = w, h
        struct.pack_into('>h', hdr, 11, 7)
        struct.pack_into('>i', hdr, 30, 1 | 0x10000)              # layer 0 + attribute layer 0
        hdr[34] = len(name)
        body = bytes(hdr) + name + bytes(range(w * h)) + bytes([0x21] * (h * (w // 2 + 1)))
        body += bytes([1]) + struct.pack('>h', 9) + bytes([2, 3, 1, 9, 9])  # one area, clamped
        npc = bytes(range(60)) + struct.pack('>h', 2) + bytes([1, 0x57]) + bytes([3, 0x3f, 0, 4])
        rec = bytearray(body)
        struct.pack_into('>i', rec, 0, len(rec) - 4)
        rec += bytes([1]) + npc
        m = M.parse_map(bytes(rec))
        self.assertEqual((m['w'], m['h'], m['name'], m['bgm'], m['tilesets']), (4, 2, 'テスト', 7, [3, -1]))
        self.assertEqual(m['layers'][0], list(range(8)))
        self.assertIsNone(m['layers'][1])
        self.assertEqual(M.tile_attribute(m, 0, 1, 0), 2)
        self.assertEqual(m['triggers'], [{'id': 9, 'type': 2, 'x0': 3, 'y0': 1, 'x1': 3, 'y1': 1}])
        self.assertEqual(m['npcs'][0]['commands'], [bytes([0x57]), bytes([0x3f, 0, 4])])
        self.assertEqual(m['end'], len(rec))


class TestBattleHelpers(unittest.TestCase):
    def test_java_ints(self):
        self.assertEqual(B.jdiv(-7, 2), -3)
        self.assertEqual(B.s32(2 ** 31), -2 ** 31)
        with self.assertRaises(ZeroDivisionError):
            B.jdiv(1, 0)
        self.assertEqual(B.split_damage(0, 1000, 3), 500)
        self.assertEqual(B.split_damage(1, 1000, 2), 650)
        self.assertEqual(B.split_damage(1, 1000, 1), 1000)

    def test_struct_mapping(self):
        from ffd.mobile import fuzz, xplat as X
        g = random.Random(4)
        items = [{'field_256': 'x', 'field_258': 2}] * 4
        a = fuzz.random_actor(g, items, True, 1, 10)
        b = X.to_btlact(a, {})
        back = X.from_btlact(b, a)
        for k, v in back.items():
            self.assertEqual(v, a[k], k)
        self.assertEqual(b.hp, a['field_694'])
        self.assertEqual(b.i32(0x1b0 + 4 * 11), a['field_761'][11])


# ========================================================================= retail
def _scratchpads():
    from ffd.services.mobile import scratchpads
    sps = [p for p in scratchpads() if 'Online' not in os.path.basename(p)]
    if not sps:
        raise unittest.SkipTest('no Mobile scratchpads (<project>/Mobile/Scratchpads or $FFL_MOBILE_SP)')
    return sps


class TestRetail(unittest.TestCase):
    def test_tables_maps_events(self):
        from ffd.containers.sp import parse_sp
        from ffd.mobile.tables import parse_all
        for p in _scratchpads():
            files = parse_sp(p)
            t = parse_all(files['boot_data.dat'])
            self.assertEqual(len(t['items']), 640)
            maps = M.all_maps(files)
            self.assertGreater(len(maps), 5, p)
            for mid, m in maps.items():
                self.assertEqual(m['end'], len(M.map_bytes(files, mid)), (p, mid))
            self.assertEqual(EV.check_layouts(maps), [], p)

    def test_bsc_boundaries(self):
        from ffd.containers.sp import parse_sp
        for p in _scratchpads():
            self.assertEqual(MB.check_boundaries(MB.parse(parse_sp(p)['bsc.dat'])), [], p)

    def test_services(self):
        from ffd.services import mobile as SM
        from ffd.services import tables as T
        a = SM.MobileAssets(SM.default_scratchpad())
        ctx = SM.MobileDataContext(a)
        self.assertEqual(len(ctx.rows('items')), 640)
        self.assertTrue(ctx.rows('shops'))
        self.assertIn('level', T.ap_calculator(ctx, 2, 300))
        ev = SM.MobileEventService(a, ctx)
        g, pack, mid = ev.maps()[0]
        self.assertIn('events', ev.events(g, mid))
        rec, lines = SM.MobileBscService(a, ctx).listing(1, 5)
        self.assertTrue(lines)

    def test_differential_known_deltas(self):
        from ffd.services.mobile import differential
        for kind in ('phys', 'normal', 'spell', 'mhit', 'ability', 'sidemods'):
            self.assertEqual(differential(kind, 150)['differ'], 0, kind)
        r = differential('mdamage', 300)
        self.assertEqual(set(r['fields']), {'T0.field_723'})      # the timed-status miss bit
        r = differential('fieldvm', 600)
        self.assertTrue(all(k.endswith(':exception') for k in r['fields']), r['fields'])

    def test_sysmes(self):
        import zipfile
        from ffd.mobile.jvm import DEFAULT_JAR
        if not os.path.isfile(str(DEFAULT_JAR)):
            self.skipTest('jar not present')
        msgs = TX.parse_sysmes(zipfile.ZipFile(str(DEFAULT_JAR)).read('sysmes.dat'))
        self.assertEqual(len(msgs), 439)
        self.assertIn('usm', TX.tag_names(msgs))


# =========================================================================== live
@unittest.skipUnless(os.environ.get('FFL_JVM_TESTS') == '1', 'set FFL_JVM_TESTS=1 (needs Java + the jar)')
class TestLiveOracle(unittest.TestCase):
    def run_family(self, *argv):
        r = subprocess.run([sys.executable, os.path.join(PY, 'tools', 'mobile_oracle.py'), *argv],
                           capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])

    def test_rand(self):
        self.run_family('rand', '--n', '40')

    def test_tables(self):
        self.run_family('tables', '--sp', 'Chapter3')

    def test_battle(self):
        self.run_family('battle', '--sp', 'Chapter3', '--n', '12')

    def test_fieldvm(self):
        self.run_family('fieldvm', '--sp', 'Chapter3', '--n', '60')

    def test_maps(self):
        self.run_family('maps', '--sp', 'Chapter3', '--load', '4')

    def test_progression_ap_text(self):
        self.run_family('progression', '--sp', 'Chapter3', '--n', '10')
        self.run_family('ap', '--sp', 'Chapter3', '--n', '20')
        self.run_family('text', '--sp', 'Chapter3')


if __name__ == '__main__':
    unittest.main()
