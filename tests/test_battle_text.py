"""Tests for the battle text (0.35.0).  Android: ``ffd.battle.text`` (``BattleClass``'s top and bottom
messages, the party / enemy / skill windows, the menu windows, the victory and result windows, the
damage digits); replay ``ffd.battle.text_vectors``.  Mobile: ``ffd.mobile.battle_text``
(``class_16``'s messages and windows).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/battle_text.md;
* vectors   — tests/fixtures/battle_text_vectors.json (synthetic GameClass + BattleClass worlds and
              what the original ARM routines did, tools/btltext_oracle.py) and
              tests/fixtures/mobile_btltext_vectors.json (seeded worlds and what the user's jar did,
              tools/mobile_btltext_oracle.py);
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

from ffd.battle import text as BT  # noqa: E402
from ffd.battle import text_vectors as BV  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.mobile import battle_text as MB  # noqa: E402
from ffd.text import tokens as T  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'battle_text_vectors.json')
MFIX = os.path.join(HERE, 'fixtures', 'mobile_btltext_vectors.json')


def _battle():
    mem = M.Mem()
    mem.map(M.GC_BASE, M.GC_SIZE)
    mem.map(BT.BC, BT.BC_SIZE)
    pool = M.Pool(mem, M.TABLE_BASE, 0x8000)
    game = T.Game(mem, M.GC_BASE, lambda n: 0, lambda k, n: 0, lambda s: 8 * len(s))
    bt = BT.BattleText(game, G.Graphics3D(None), lambda: 0, lambda: 0, {})
    return bt, mem, pool


# ============================================================================ Android
class TestTopMessage(unittest.TestCase):
    def test_timer_scaled_by_speed(self):
        """``StartTopMessage``: t > 0 becomes max(1, speed · t / 16) (the shift rounds toward zero)."""
        bt, mem, _ = _battle()
        for speed, t, want in ((16, 30, 30), (8, 3, 1), (-16, 1, 1), (24, 10, 15), (16, -2, -2)):
            mem.w32(BT.BC + BT.B_SPEED, speed)
            bt.start_top_message(b'Fire', t)
            self.assertEqual(mem.s32(BT.BC + BT.B_TOP_TIME), want)
            self.assertEqual(mem.s32(BT.BC + BT.B_TOP_ICON), -1)
            self.assertEqual(mem.cstr(BT.BC + BT.B_TOP_TEXT), b'Fire')

    def test_exec(self):
        """``TopMessageExec``: −1 stays, −2 waits for a tap (then the SE and off), below −2 counts up,
        a positive timer counts down and switches the message off at 0."""
        bt, mem, _ = _battle()
        calls = []
        bt.record_fn = lambda *a: calls.append(a)
        bt.touch_fn = lambda: 1
        for t, after, on in ((-1, -1, 1), (-2, -2, 0), (-4, -3, 1), (1, 0, 0), (3, 2, 1), (0, 0, 1)):
            mem.w8(BT.BC + BT.B_TOP_ON, 1)
            mem.w32(BT.BC + BT.B_TOP_TIME, t)
            bt.top_message_exec()
            self.assertEqual((mem.s32(BT.BC + BT.B_TOP_TIME), mem.u8(BT.BC + BT.B_TOP_ON)), (after, on), t)
        self.assertEqual(calls, [('ReserveSE', 1)])


class TestStatus(unittest.TestCase):
    def test_error_message_priority(self):
        """``DrawPlayerErrorStatus2Msg``: the first of KO (bit 7, 0x11F), status-2 bit 0 (0x127),
        bits 12, 11, 9, 14, 10, 8, status-2 bit 6."""
        bt, mem, pool = _battle()
        sysmes = pool.alloc(8 * 0x160)
        for k in range(0x160):
            mem.w64(sysmes + 8 * k, pool.cstr(b'm%x' % k))
        mem.w64(M.GC_BASE + T.GC_SYSMES, sysmes)
        a = bt.act(0)
        shown = []
        bt.text.draw_string = lambda s, x, y, f: shown.append(s)
        for st, st2, want in ((0x1080, 0, b'm11f'), (0x1800, 0, b'm124'), (0, 1, b'm127'), (0x100, 0, b'm120'),
                              (0, 0x40, b'm152')):
            mem.w32(a + BT.A_STATUS, st)
            mem.w32(a + BT.A_STATUS2, st2)
            bt.draw_player_error_status2_msg(a, 0, 0)
            self.assertEqual(shown[-1], want)
        n = len(shown)
        mem.w32(a + BT.A_STATUS, 0)
        mem.w32(a + BT.A_STATUS2, 0)
        bt.draw_player_error_status2_msg(a, 0, 0)
        self.assertEqual(len(shown), n)

    def test_enemy_groups(self):
        """``CalcEnemyGroup``: alive, not KO'd enemies grouped by id in order; reserve ones (+0xba bit 0)
        counted into a trailing 0xDF row."""
        bt, mem, pool = _battle()
        for k, (ident, reserve) in enumerate(((7, 0), (7, 0), (3, 0), (7, 0), (9, 1))):
            a = bt.act(5 + k)
            mem.w8(a, 1)
            mem.w32(a + BT.A_ID, ident)
            mem.w8(a + 0xba, reserve)
            mem.w64(a + BT.A_OBJ, pool.alloc(0x100))
        bt.calc_enemy_group()
        rows = [(mem.s32(BT.BC + BT.B_GROUPS + 8 * g), mem.s32(BT.BC + BT.B_GROUPS + 8 * g + 4)) for g in range(4)]
        self.assertEqual(rows, [(7, 3), (3, 1), (0xdf, 1), (-1, 0)])


class TestDamage(unittest.TestCase):
    def test_digits(self):
        """``PlayDamageEfc``: one digit per number part, most significant first, u = digit · 16, the
        row 0 / 0x10 (heal) / 0x20 (MP), the run offset (parts − digits) · 8 − 8."""
        bt, mem, pool = _battle()
        a = bt.act(0)
        mem.w32(a + BT.A_DMG_FLAGS, 0x10)
        mem.w32(a + BT.A_DMG_HP, -1234)
        mem.w64(a + BT.A_OBJ, pool.alloc(0x200))
        e = pool.alloc(0x200)
        kinds, parts = pool.alloc(0x40), pool.alloc(0x80)
        ctrls = []
        for k in range(4):
            c = pool.alloc(0xc0)
            mem.w8(c + 0x20, 1)
            mem.w64(c + 0x28, pool.alloc(8))
            mem.w64(parts + 0x20 * k + 8, c)
            ctrls.append(c)
        mem.w32(e + 0x54, 4)
        mem.w64(e + 0x58, kinds)
        mem.w64(e + 0x100, parts)
        bt.effect_play_fn = lambda *args: e
        self.assertEqual(bt.play_damage_efc(a, True), e)
        self.assertEqual([mem.f32(c + 0x38) for c in ctrls], [16.0, 32.0, 48.0, 64.0])
        self.assertEqual({mem.f32(c + 0x3c) for c in ctrls}, {0.0})                # damage: row 0
        self.assertEqual({mem.f32(c + 0x54) for c in ctrls}, {-8.0})


@unittest.skipUnless(os.path.isfile(FIX), 'battle_text_vectors.json not exported')
class TestVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIX) as fh:
            cls.doc = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.doc['schema'], BV.SCHEMA)
        self.assertEqual({v['case'] for v in self.doc['vectors']}, set(BV.FAMILIES))

    def test_replay(self):
        bad = [i for i, v in enumerate(self.doc['vectors']) if not BV.replay(v)[0]]
        self.assertEqual(bad, [], f'{len(bad)} battle text vectors differ')


# ============================================================================ Mobile
def _mworld():
    return {'sys': ['s%d' % k for k in range(300)], 'layout': b'\0\0', 'jobs': [], 'items': [{}] * 640,
            'magic': [], 'abil': [], 'cmds': [], 'sp16': [], 'members': [{171: 'Bartz'}] * 20, 'exp': b'',
            'f286': [], 'monsters': ['Goblin', 'Bomb', None] + ['m%d' % k for k in range(3, 230)]}


def _mcase(c=None, acts=None, keys=0):
    act = {'683': False, '685': None, '686': 0, '716': 0, '721': 0, '722': 0, '813': 0, '814': 0, '832': 16,
           '833': 16}
    cc = {'578': False, '579': 0, '580': False, '581': False, '582': None, '583': 0, '584': 16, '585': 12,
          '586': 0, '587': 0, '588': 0, '589': 0, '590': False, '591': -1, '606': 16, '608': 0, '547': 0,
          '548': 0, '625': [0] * 10, '626': [0] * 10, '660': [[-1, 0] for _ in range(5)], '558': None}
    cc.update({str(k): v for k, v in (c or {}).items()})
    return {'o': {'93': 10}, 'j': {'883': 0, '886': keys, '896': 240}, 'pics': [None] * 20, 'slots': [0, 1],
            'n_img': 2, 'u_int': [0] * 16, 'u_str': [None] * 16, 'u_mem': None, 'fmt_i': [0] * 4,
            'fmt_s': [''] * 4, 'x': {'f292': '', 'f356': 0, 'm415': False, 'm416': False}, 'c': cc,
            'acts': acts or [dict(act) for _ in range(13)]}


class TestMobileMessage(unittest.TestCase):
    def test_typewriter(self):
        """``method_597`` at speed 0: every character of the message in one step, ``<C n>`` the colour
        (``field_872[n]``), ';' a new line 16 px lower at x 16, ``<E>`` ends (the window again)."""
        m = MB.BattleTextModel(_mworld(), _mcase())
        m.bottom('A<C2>B;C<E>D')
        m.rec.calls.clear()
        m.bottom_step()
        strings = [c[2:] for c in m.rec.calls if c[1] == 'drawString']
        self.assertEqual(strings, [['A', 16, 182], ['B', 22, 182], ['C', 16, 198]])
        colours = [c[2] for c in m.rec.calls if c[1] == 'setColor']
        self.assertEqual(colours[:2], [-1, -65536])
        self.assertTrue(m.C[581])
        self.assertEqual(m.C[583], len('A<C2>B;C<E>D'))

    def test_speed_and_wait(self):
        """``<S n>`` sets the speed (one character a tick when positive, every n-th tick);
        ``<W n>`` waits n ticks; ``<K>`` waits for the key mask 1048608."""
        m = MB.BattleTextModel(_mworld(), _mcase(keys=MB.KEY_OK))
        m.bottom('<S1>AB<W2>C<K>D')
        drawn = []
        for _ in range(10):              # A, B, <W2> + 2 waits, C, <K>, the key, D
            n0 = len(m.rec.calls)
            m.bottom_step()
            drawn += [c[2] for c in m.rec.calls[n0:] if c[1] == 'drawString']
        self.assertEqual(drawn, ['A', 'B', 'C', 'D'])

    def test_enemy_groups(self):
        """``method_701``: groups by id; a hidden enemy (flag 65536) goes to a trailing 223 row."""
        acts = []
        for k in range(13):
            on = k >= 5 and k < 9
            acts.append({'683': on, '685': None, '686': (0, 0, 1, 2)[k - 5] if on else 0, '716': 0, '721': 0,
                         '722': 65536 if k == 8 else 0, '813': 20 * k, '814': 0, '832': 16, '833': 16})
        m = MB.BattleTextModel(_mworld(), _mcase(acts=acts))
        m.enemies()
        self.assertEqual(m.C[660][:3], [[0, 2], [1, 1], [223, 1]])
        names = [c[2] for c in m.rec.calls if c[1] == 'drawString']
        self.assertEqual(names, ['Goblin', '2', 'Bomb', 'm223'])


@unittest.skipUnless(os.path.isfile(MFIX), 'mobile_btltext_vectors.json not exported')
class TestMobileVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MFIX) as fh:
            cls.doc = json.load(fh)

    def test_replay(self):
        self.assertEqual(self.doc['schema'], MB.SCHEMA)
        bad = [i for i, v in enumerate(self.doc['vectors']) if not MB.replay(v, self.doc['dims'])[0]]
        self.assertEqual(bad, [], f'{len(bad)} Mobile battle text vectors differ')


# ============================================================================ oracles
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
        env = dict(os.environ, FFD_LIBJNIPROXY=SO)
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'btltext_oracle.py'), 'diff', '--n', '4',
                            '--seed', 'unittest'], capture_output=True, text=True, env=env, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


@unittest.skipUnless(_have_jvm(), "needs Java + the user's FFL Mobile jar")
class TestMobileOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'mobile_btltext_oracle.py'), '--n', '40',
                            '--seed', '4243'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
