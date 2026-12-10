"""Tests for ffd.bsc (bsc.dat battle-script VM).

Three tiers (run with ``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built byte strings; always run, contain no game data;
* retail    — skip unless the user's ``Android/raw_obb/bsc.dat`` exists
              (override with FFD_BSC=...); corpus-wide invariants;
* oracle    — skip unless ``unicorn`` + ``pyelftools`` are installed and the
              user's ``libjniproxy.so`` exists (FFD_LIBJNIPROXY=...); compares
              the toolkit against the ORIGINAL ARM64 BattleScriptExec.
"""

import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.bsc import parse_bsc, decode_instruction, disassemble_script, opcode_length  # noqa
from ffd.bsc.vm import BscVM, BscHost, Frame, calc, compare, weighted_choice  # noqa


def _find(env, *rel):
    p = os.environ.get(env)
    if p and os.path.isfile(p):
        return p
    for r in rel:
        q = os.path.join(PROJECT, *r)
        if os.path.isfile(q):
            return q
    return None


BSC = _find('FFD_BSC', ('Android', 'raw_obb', 'bsc.dat'), ('Android', 'proper_obb', 'bsc.dat'))
FORM = _find('FFD_FORM', ('Android', 'raw_obb', 'form.bin'), ('Android', 'proper_obb', 'form.bin'))
BOOT = _find('FFD_BOOT', ('Android', 'raw_obb', 'boot_data.dat'), ('Android', 'proper_obb', 'boot_data.dat'))
SO = _find('FFD_LIBJNIPROXY', ('Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so'),
           ('Decomp', 'FF-DIMENSIONS-v1.6.6-Modded', 'lib', 'arm64-v8a', 'libjniproxy.so'))


def make_bsc(bank_records):
    """Build a synthetic bsc.dat: bank_records = [[bytes|None per slot], ...]."""
    sections = []
    for recs in bank_records:
        n = len(recs)
        table, body = [], b''
        for r in recs:
            table.append(4 * n + len(body))
            body += r or b''
        sections.append(struct.pack('>%dI' % n, *table) + body)
    head = 4 + 4 * len(sections) + 4
    offs, pos = [], head
    for s in sections:
        offs.append(pos)
        pos += len(s)
    return struct.pack('<I', len(sections)) + struct.pack('<%dI' % len(offs), *offs) + \
        struct.pack('<I', pos) + b''.join(sections)


def record(hooks, main, extra=b''):
    return struct.pack('>4h', *hooks) + main + extra


class TestContainerSynthetic(unittest.TestCase):
    def setUp(self):
        # slot 0: main only; slot 1: empty (aliases 2); slot 2: init hook + main
        r0 = record((-1, -1, -1, -1), b'\x0a\x02\x64\x00\x00\x01\xff')
        init = b'\x07\x02\x00\x05\x00\xff'           # FLAG btl_flag[5] = on ; END
        r2 = record((6, -1, -1, -1), b'\xff', init)  # hook0 at +0: entry = rec+0+6... see below
        self.data = make_bsc([[r0, b'', r2], [record((-1,) * 4, b'\xff')]])
        self.bsc = parse_bsc(self.data)

    def test_action_census(self):
        from ffd.bsc.census import action_census, actions_by_id
        # slot 0 main: TARGET 2; ACTION command 1; END. ACTION_RANDOM in a second bsc below.
        uses = action_census(self.bsc)
        self.assertEqual([(u.type, u.id, u.target_mode, u.weight, u.slots) for u in uses], [(0, 1, 2, None, [0])])
        r = record((-1,) * 4, b'\x0a\xfa\x65\x02\x5a\x00\x00\x01\x0a\x01\x01\xc3\xff')
        uses = action_census(parse_bsc(make_bsc([[r], [record((-1,) * 4, b'\xff')]])))
        self.assertEqual([(u.type, u.id, u.target_mode, u.weight) for u in uses], [(0, 1, 250, 90), (1, 451, 250, 10)])
        self.assertEqual(actions_by_id(uses), {451: [0]})

    def test_layout(self):
        self.assertEqual(len(self.bsc.records), 2)
        self.assertEqual(self.bsc.end_offset, len(self.data))
        r0 = self.bsc.record(0, 0)
        self.assertEqual(r0.entry(4), r0.offset + 8)
        self.assertIsNone(r0.entry(0))

    def test_empty_slot_aliases_next(self):
        self.assertTrue(self.bsc.is_empty_slot(0, 1))
        self.assertIs(self.bsc.record(0, 1), self.bsc.record(0, 2))
        self.assertEqual(self.bsc.record(0, 2).shared_ids, [1])

    def test_hook_is_relative_to_its_own_word(self):
        r2 = self.bsc.record(0, 2)
        # hook0 value 6 at r2.offset+0 -> entry r2.offset+6?  engine: record + 2*mode + hook
        self.assertEqual(r2.entry(0), r2.offset + 0 + 6)


class TestDecodeSynthetic(unittest.TestCase):
    """Operand layouts read from BattleScriptExec; ARM-verified by tools/bsc_oracle.py."""

    CASES = [
        ('08 03 00000009 01 00 00000005', 'CALC', 12),
        ('09 01 03 00000004 02 00 0000001e 0008', 'IF_CMP', 15),
        ('09 00 02 0007 01 01 0005', 'IF_FLAG', 9),
        ('09 02 07 00000001 01 00 0005', 'IF_STATUS', 11),
        ('09 03 01 012f 0042', 'IF_HIT_BY', 7),
        ('09 04 02 00 0030 001c', 'IF_EXISTS', 8),
        ('09 05 00 0001 0004', 'IF_LEARNED', 7),
        ('09 07 0004', 'IF_FALSE', 4),
        ('65 02 5a 00 0001 0a 01 0150', 'ACTION_RANDOM', 10),
        ('6e 04 00 00 00 0064 00 fb 05 02 00000009', 'ATK_FORMULA', 15),
        ('6e 01 00 00 00 0064 00 0010 00 00 0000', 'ATK_MAGIC', 14),
        ('6e 00 00 00 00 0064 00 00 0000', 'ATK_PHYSICAL', 11),
        ('6e 09 00 00 00 0064', 'ATK_NONE', 7),
        ('1b 00 00 05 0000 00 ff', 'EFFECT', 8),
        ('37 00 00000020 00', 'STATUS_BITS', 7),
        ('13', 'END_13', 1),
    ]

    def test_cases(self):
        for hexs, name, length in self.CASES:
            buf = bytes.fromhex(hexs.replace(' ', ''))
            ins = decode_instruction(buf, 0)
            self.assertEqual((ins.name, ins.length), (name, length), hexs)
            self.assertEqual(opcode_length(buf, 0), length, hexs)

    def test_branch_targets(self):
        j = decode_instruction(bytes.fromhex('01fec1'), 0x100 - 0x100)
        self.assertEqual(j.target, 1 + (-0x13f))
        i = decode_instruction(bytes.fromhex('09040200 0030 001c'.replace(' ', '')), 0)
        self.assertEqual(i.target, 6 + 0x1c)          # relative to the rel word itself


class TestVMSemantics(unittest.TestCase):
    def test_calc(self):
        self.assertEqual(calc(0, 5, 7), 7)
        self.assertEqual(calc(2, 5, 7), -2)
        self.assertEqual(calc(4, -7, 2), -3)           # truncates toward zero
        self.assertEqual(calc(5, -7, 2), -1)
        self.assertEqual(calc(4, 9, 0), 0)
        self.assertEqual(calc(5, 9, 0), 0)
        self.assertEqual(calc(3, 0x10000, 0x10000), 0) # 32-bit wrap
        self.assertEqual(calc(9, 5, 7), 5)             # >8: dst unchanged (ARM-verified)

    def test_compare(self):
        self.assertTrue(compare(2, -1, 0))
        self.assertFalse(compare(6, 1, 1))             # unknown cmp = false

    def test_weighted_choice_bias(self):
        pick = lambda W, r: weighted_choice([(w, 1, k) for k, w in enumerate(W)], lambda n: r)[1]
        self.assertEqual([pick((1, 1, 1), r) for r in range(3)], [0, 0, 1])   # last never
        self.assertEqual(pick((0, 5, 0), 0), 0)                               # zero weight hit
        self.assertEqual(sum(pick((90, 10), r) == 0 for r in range(100)), 91)

    def _vm(self, code, host=None):
        host = host or BscHost()
        vm = BscVM(b'\0' * 16 + code + b'\x52' * 8, host)
        vm.push(Frame(priority=1, owner=5, selected=5, pc=16))
        return vm, vm.exec()

    def test_flow(self):
        vm, ret = self._vm(bytes.fromhex('0205'))
        self.assertEqual((ret, vm.frames[0].pc), (1, 18))
        vm, ret = self._vm(bytes.fromhex('f0'))
        self.assertEqual((ret, vm.top, vm.frames[0].pc), (0, 0, 17))
        vm, ret = self._vm(bytes.fromhex('13'))            # unhandled = END
        self.assertEqual((ret, vm.top), (0, -1))

    def test_action_yields_only_when_queued(self):
        class H(BscHost):
            def set_action(self, fr, t, i):
                return t == 1
        vm, ret = self._vm(bytes.fromhex('640000016401 0150'.replace(' ', '')), H())
        self.assertEqual((ret, vm.frames[0].pc), (1, 16 + 8))

    def test_if_flag_clear(self):
        class H(BscHost):
            flag = True
            def get_flag(self, fr, b, k): return self.flag
            def set_flag(self, fr, b, k, v): self.flag = v
        h = H()
        vm, ret = self._vm(bytes.fromhex('0900 02 0007 00 01 0005'.replace(' ', '')), h)
        self.assertFalse(h.flag)
        self.assertEqual(vm.frames[0].pc, 16 + 9 + 1)      # TRUE -> fall through


VECTORS = os.path.join(HERE, 'fixtures', 'bsc_vm_vectors.json')


class _VectorHost(BscHost):
    """Mirrors the minimal BattleClass state used by tools/bsc_oracle.py."""

    OFF = {0: 0xb4, 1: 0xb8, 7: 0x1a4}

    def __init__(self, v):
        self.vars = {int(k): x for k, x in v['vars'].items()}
        self.flags = {int(k): x for k, x in v['flags'].items()}
        self.status = {int(k): x for k, x in v['status'].items()}
        self.actors = {a[0]: (a[1], a[2]) for a in v['actors']}
        self.party, self.rv, self.actions = v['party'], v['rand'], []

    def get_flag(self, fr, bank, key): return bool(self.flags.get(key)) if bank == 2 else False
    def set_flag(self, fr, bank, key, val):
        if bank == 2: self.flags[key] = int(val)
    def get_value(self, fr, bank, key):
        if bank == 0: return key
        if bank == 3: return self.vars.get(key, 0)
        if bank == 5:
            lo, hi = (key >> 16) & 0xFFFF, key & 0xFFFF
            return lo if hi < lo else self.rand(hi - lo + 1) + lo
        return 0
    def set_value(self, fr, bank, key, val):
        if bank == 3: self.vars[key] = val
    def var(self, key): return self.vars.get(key, 0)
    def rand(self, n): return (self.rv & 0x7FFFFFFF) % n if n else 0
    def get_status(self, fr, f): return self.status.get(f, 0) if fr.selected == 5 else 0
    def clear_status(self, fr, f, m): self.status[f] = self.status.get(f, 0) & ~m & 0xFFFFFFFF
    def search(self, fr, kind, ident):
        if kind == 0: return fr.owner
        rng = range(self.party) if kind == 1 else range(5, 13) if kind == 2 else ()
        for slot in rng:
            if slot in self.actors and self.actors[slot][1] == ident: return slot
        return None
    def set_action(self, fr, t, i):
        self.actions.append([t, i]); return False


@unittest.skipUnless(os.path.isfile(VECTORS), 'tests/fixtures/bsc_vm_vectors.json missing')
class TestReferenceVMAgainstARMVectors(unittest.TestCase):
    """Replays ARM-derived vectors (synthetic programs) — no binary needed."""

    def test_vectors(self):
        import json
        with open(VECTORS) as f:
            doc = json.load(f)
        start, pad = doc['program_offset'], bytes.fromhex(doc['padding']) * 32
        bad = []
        for v in doc['vectors']:
            h = _VectorHost(v)
            vm = BscVM(b'\0' * start + bytes.fromhex(v['code']) + pad, h)
            fr = Frame(bank=0, mode=4, priority=1, owner=5, selected=5, pc=start, attacker=5, target=5)
            vm.push(fr)
            ret = vm.exec()
            e = v['expect']
            got = {'ret': ret, 'top': vm.top, 'pc': fr.pc if vm.top >= 0 else None,
                   'selected': fr.selected,
                   'vars': {k: h.vars.get(int(k), 0) for k in e['vars']},
                   'flags': {k: h.flags.get(int(k), 0) for k in e['flags']},
                   'status': {k: h.status.get(int(k), 0) for k in e['status']},
                   'actions': h.actions}
            if got != e:
                bad.append((v['family'], v['code'], got, e))
        self.assertEqual(bad[:5], [], f'{len(bad)}/{len(doc["vectors"])} vectors disagree')


@unittest.skipUnless(BSC, 'retail bsc.dat not found (set FFD_BSC)')
class TestRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BSC, 'rb') as f:
            cls.bsc = parse_bsc(f.read())

    def test_validate(self):
        from bsc_disasm import validate
        for name, ok, detail in validate(self.bsc):
            self.assertTrue(ok, f'{name}: {detail}')

    def test_counts(self):
        self.assertEqual(len(self.bsc.distinct_records(0)), 645)
        self.assertEqual(len(self.bsc.distinct_records(1)), 195)
        empty0 = [i for i in range(1025) if self.bsc.is_empty_slot(0, i)]
        self.assertEqual(empty0[:5], [245, 384, 385, 386, 387])

    def test_goblin_ai(self):
        rec, entries, ins = disassemble_script(self.bsc, 0, 1)
        seq = [ins[pc] for pc in sorted(ins)]
        self.assertEqual([i.name for i in seq], ['TARGET', 'ACTION_RANDOM', 'END_ACTION'])
        self.assertEqual(seq[1].args['choices'], [(90, 0, 1), (10, 1, 336)])  # Attack / Goblin Punch

    def test_magic_pot_counter_checks_item_effects(self):
        rec, entries, ins = disassemble_script(self.bsc, 0, 409)
        ids = sorted(i.args['id'] for i in ins.values() if i.name == 'IF_HIT_BY')
        self.assertEqual(ids, [299, 301, 303])          # Hi-Potion / Ether / Elixir effects
        self.assertIn('counter', entries)

    @unittest.skipUnless(FORM, 'form.bin not found')
    def test_formation_scripts_exist(self):
        from ffd.formats.form_bin import parse_form_bin_android
        with open(FORM, 'rb') as f:
            fb = parse_form_bin_android(f.read())
        used = {r['battle_script'] for recs in fb.values() for r in recs.values()} - {0}
        self.assertEqual(used, {1000, 1001, 1002, 1003, 1004})
        for sid in used:
            self.assertFalse(self.bsc.is_empty_slot(0, sid))
        self.assertEqual(fb[0][150]['battle_script'], 1000)


@unittest.skipUnless(BSC and BOOT, 'retail bsc.dat / boot_data.dat not found')
class TestBank1Links(unittest.TestCase):
    """magic body[28..29] and ability body[20..21]-1 point at bank-1 scripts."""

    def test_every_action_script_has_exactly_one_owner(self):
        import collections
        from ffd.abilities.parser import parse_magic_android, parse_command_abilities_android
        with open(BSC, 'rb') as f:
            bsc = parse_bsc(f.read())
        with open(BOOT, 'rb') as f:
            boot = f.read()
        refs = collections.Counter()
        for r in parse_magic_android(boot):
            v = struct.unpack_from('>h', r['body'], 28)[0]
            if v > 0:
                refs[v] += 1
        for r in parse_command_abilities_android(boot):
            v = struct.unpack_from('>h', r['body'], 20)[0]
            if v > 0:
                refs[v - 1] += 1
        # Only the two unused "Dummy" abilities (40/41 -> 840/841) point at
        # empty slots (they would run Boost Jump's record 845).
        self.assertEqual({sid for sid in refs if bsc.is_empty_slot(1, sid)}, {840, 841})
        owners = {r.script_id for r in bsc.distinct_records(1)}
        self.assertEqual(owners - set(refs), {1, 183})
        self.assertEqual(max(refs.values()), 1)


@unittest.skipUnless(BSC and BOOT, 'retail bsc.dat / boot_data.dat not found')
class TestAttackCensus(unittest.TestCase):
    """Who uses each ATTACK (0x6E) sub-op — purpose evidence for the labels
    (docs/formats/battle_scripts.md §6.2, battle_resolution.md §7.7)."""

    @classmethod
    def setUpClass(cls):
        from ffd.bsc import census as C
        from ffd.abilities.parser import parse_magic_android, parse_command_abilities_android
        with open(BSC, 'rb') as f:
            cls.bsc = parse_bsc(f.read())
        with open(BOOT, 'rb') as f:
            boot = f.read()
        cls.ml, cls.cl = C.action_links(parse_magic_android(boot), parse_command_abilities_android(boot))
        cls.sites = C.find_sites(cls.bsc, 0x6E)
        cls.C = C

    def _owners(self, s):
        return sorted(i for sid in s.slots for i, _ in self.ml.get(sid, []))

    def test_counts(self):
        by = self.C.summarize(self.sites)
        self.assertEqual({k: (v['sites'], v['bank0_records']) for k, v in by.items() if k in (1, 2, 5)},
                         {1: (8, 0), 2: (1, 0), 5: (6, 0)})     # monsters never use normal magic / steal
        self.assertTrue(all(k in (0, 1, 2, 3, 4, 5) for k in by))

    def test_normal_magic_sites(self):
        s12 = [s for s in self.sites if s.args['sub'] in (1, 2)]
        real = [(s.args['sub'], s.args['power'], s.args['base'], s.args['status'], self._owners(s))
                for s in s12 if s.args['power']]
        # the two damaging uses: summon Chocobo (magic 50, INT) and Runic Requiem (122, MND,
        # sure hit + ignore defence) — the rest are zero-power "touches"
        self.assertEqual(sorted(real), [(1, 100, 32, 0, [50]), (2, 100, 128, 3, [122])])
        self.assertEqual(sum(1 for s in s12 if s.args['power'] == 0), 7)

    def test_steal_sites_belong_to_steal_commands(self):
        from ffd.bsc import census as C
        whats = sorted((s.args['what'], tuple(sorted(i for sid in s.slots for i, _ in self.cl.get(sid, []))))
                       for s in self.sites if s.args['sub'] == 5)
        self.assertIn((2, (30,)), whats)          # Steal
        self.assertIn((2, (31,)), whats)          # Mug
        self.assertIn((1, (28,)), whats)          # Pickpocket (gil)

    @unittest.skipUnless(FORM, 'form.bin not found')
    def test_bank0_users_are_placed(self):
        from ffd.formats.form_bin import parse_form_bin_android
        with open(FORM, 'rb') as f:
            placed, fscripts = self.C.form_usage(parse_form_bin_android(f.read()))
        mons = {sid for s in self.sites if s.bank == 0 for sid in s.slots if sid < 1000}
        self.assertTrue(mons)
        self.assertEqual(mons - placed, set())


try:
    import bsc_oracle
    HAVE_ORACLE = bsc_oracle.HAVE_DEPS and SO is not None
except Exception:  # pragma: no cover
    HAVE_ORACLE = False


@unittest.skipUnless(HAVE_ORACLE, 'unicorn/pyelftools or libjniproxy.so missing')
class TestAgainstOriginalARM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = bsc_oracle.Oracle(SO)

    def test_all_instruction_lengths(self):
        bad = [l for l, ok in bsc_oracle.verify_lengths(self.o) if not ok]
        self.assertEqual(bad, [])

    def test_reference_vm_differential(self):
        ok, total, fails = bsc_oracle.differential(self.o, quick=True)
        self.assertEqual(fails, [], f'{ok}/{total}')


if __name__ == '__main__':
    unittest.main()
