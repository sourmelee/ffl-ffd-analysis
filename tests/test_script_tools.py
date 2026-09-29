"""Tests for ``ffd.services.scripts`` (Script Tools): the bsc stepper on the reference VM, the
interactive host, event-packet links and the usage index.  Synthetic tests always run; the
retail tier needs ``Android/raw_obb`` (bsc.dat, boot_data.dat, system_message.dat, mpk packs)."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

from ffd.services import scripts as S  # noqa: E402

RAW = os.environ.get('FFD_RAW_OBB') or os.path.join(PROJECT, 'Android', 'raw_obb')


class _Ctx:
    def available(self):
        return False

    def sysmsg(self):
        return {}


class TestEventLinks(unittest.TestCase):
    def setUp(self):
        self.ev = S.EventService(None, _Ctx())

    def test_semantic_ids(self):
        self.assertEqual(self.ev.links(bytes([0x08, 0, 0x01, 0xa4, 1])), [('item 420', 'items', 420)])
        self.assertEqual(self.ev.links(bytes([0x0e, 0, 1, 0, 7, 1])), [('magic 7', 'magic', 7)])
        self.assertEqual(self.ev.links(bytes([0x25, 7, 72, 1, 3, 0, 2]))[0][1:], ('effect', (7, 72)))
        self.assertEqual(self.ev.links(bytes([0x50, 0, 0, 12] + [0] * 18)), [('formation 12', 'formation', 12)])
        self.assertEqual(self.ev.links(bytes([0x50, 1, 0, 12] + [0] * 18)), [])     # indirect: a variable
        self.assertEqual(self.ev.links(bytes([0x57])), [])

    def test_shop_packet(self):
        blk = bytes([0x4f, 1, 0, 14, 0, 0, 0, 0, 0, 2]) + struct.pack('>2H', 5, 9) + bytes(124)
        self.assertEqual([x[1:] for x in self.ev.links(blk)], [('magic', 5), ('magic', 9)])


class TestHost(unittest.TestCase):
    def test_host_state_and_log(self):
        class Svc:
            def namer(self, kind, i):
                return {('magic', 3): 'Fire'}.get((kind, i))
        h = S._Host(Svc(), seed=3)
        self.assertEqual(h.get_value(None, 0, 42), 42)          # bank 0 = literal
        h.set_value(None, 3, 36, 40)
        self.assertEqual(h.var(36), 40)
        h.forced_rand = 7
        self.assertEqual(h.rand(100), 7)
        self.assertTrue(h.set_action(None, 1, 3))
        self.assertIn('ACTION magic 3 <Fire>', h.log)
        h.actors[(0, 5)] = 2
        self.assertEqual(h.search(None, 0, 5), 2)


def _retail(*names):
    return all(os.path.isfile(os.path.join(RAW, n)) for n in names)


@unittest.skipUnless(_retail('bsc.dat', 'boot_data.dat'), 'needs Android/raw_obb/bsc.dat + boot_data.dat')
class TestRetailBsc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.services.assets import AssetSource
        from ffd.services.tables import DataContext
        a = AssetSource(raw_dir=RAW)
        cls.svc = S.BscService(a, DataContext(a))

    def test_listing_is_named(self):
        rec, lines = self.svc.listing(0, 409)                 # Magic Pot
        self.assertIsNotNone(rec)
        self.assertEqual(lines[0].label, 'main')
        if _retail('system_message.dat'):
            self.assertTrue(any('Elixir' in ln.text for ln in lines))

    def test_goblin_attacks(self):
        st = self.svc.stepper(0, 1, 'main', seed=1)
        self.assertEqual(st.step(), 1)                        # queued an action
        self.assertTrue(any(x.startswith('ACTION ability 1') for x in st.host.log))
        for _ in range(5):
            if st.finished:
                break
            st.step()
        self.assertTrue(st.finished)

    def test_every_monster_script_steps(self):
        bad = []
        for i, _label, empty in self.svc.scripts(0):
            if empty:
                continue
            st = self.svc.stepper(0, i, 'main', seed=i)
            try:
                for _ in range(4):
                    if st.finished:
                        break
                    st.step()
            except Exception as e:                            # host must satisfy every opcode
                bad.append((i, repr(e)))
        self.assertEqual(bad, [])


@unittest.skipUnless(_retail('boot_data.dat') and os.path.isdir(RAW) and
                     any(n.startswith('mpkh') for n in os.listdir(RAW)), 'needs the map packs')
class TestRetailEvents(unittest.TestCase):
    def test_opening_effect_is_indexed(self):
        from ffd.services.assets import AssetSource
        from ffd.services.tables import DataContext
        a = AssetSource(raw_dir=RAW)
        ev = S.EventService(a, DataContext(a))
        self.assertGreater(len(ev.maps()), 1000)
        idx = ev.usage_index()
        self.assertIn((0, 0, 3, 3), idx[('effect', (7, 72))])
        self.assertGreater(len(idx[('op', 0x4f)]), 100)
