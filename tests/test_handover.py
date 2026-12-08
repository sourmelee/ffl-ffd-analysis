"""Field ↔ battle hand-over (``ffd/field/handover.py``; battle_resolution.md §8.20).

The fixture ``tests/fixtures/field_handover_vectors.json`` (schema
``fforacle.field.handover/1``) holds outputs of the ORIGINAL routines
(GetReferenceBattle, ScriptEncount + LoadFormation, ModeBattlePause) on synthetic states,
replayed through the model.  No game data.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'tools'))

from ffd.field import handover as H  # noqa: E402

VECTORS = os.path.join(HERE, 'fixtures', 'field_handover_vectors.json')


def _form(records, bank=0):
    """A one-bank form.bin image: records = {fid: bytes}."""
    n = max(records) + 1
    table, body = [], b''
    for fid in range(n):
        rec = records.get(fid)
        table.append(0 if rec is None else 2 * n + len(body))
        body += rec or b''
    head = bytearray(4 + 4 * 16)
    struct.pack_into('<I', head, 4 + 4 * bank, len(head))
    return bytes(head) + b''.join(struct.pack('>H', t) for t in table) + body


def _op(*vals, indirect=()):
    out = bytearray([0x50])
    for k, v in enumerate(vals):
        out += bytes([1 if k in indirect else 0]) + struct.pack('>H', v & 0xffff)
    return bytes(out)


class TestReferences(unittest.TestCase):
    def test_outcome_type3(self):
        w, d = [0] * H.BANK2 * 5, bytes(0x40)
        self.assertEqual(H.get_reference_battle(w, d, 0x100, 3, 0), 1)     # victory
        self.assertEqual(H.get_reference_battle(w, d, 0x200, 3, 0), 0)     # defeat
        self.assertEqual(H.get_reference_battle(w, d, 0x400, 3, 0), 2)     # escaped
        self.assertEqual(H.get_reference_battle(w, d, 0x600, 3, 0), 2)

    def test_descriptor_variables(self):
        w = list(range(640))
        d = bytearray(0x40)
        d[0x29], d[0x2a], d[0x2b], d[0x2c], d[0x2d], d[0x2e] = 1, 2, 3, 10, 11, 12
        self.assertEqual([H.get_reference_battle(w, bytes(d), 0, 0, i) for i in (0, 1, 2, 3)],
                         [12, 11, 10, 0])
        self.assertEqual(H.get_reference_battle(w, bytes(d), 0, 2, 7), 10)
        self.assertEqual(H.get_reference_battle(w, bytes(d), 0, 1, 0), 1 | 2 << 8 | 3 << 20)

    def test_indirect_operands_are_bank2(self):
        w = [0] * 640
        w[H.BANK2 + 5] = 42
        self.assertEqual(H.reference_index(w, True, 5), 42)
        self.assertEqual(H.reference_index(w, False, 5), 5)


class TestScriptEncount(unittest.TestCase):
    def test_flags_and_formation(self):
        rec = bytes([1]) + struct.pack('>h', 1001) + bytes([2]) \
            + struct.pack('>hhh', 7, 10, 20) + b'\x00' + struct.pack('>hhh', 8, 30, 40) + b'\x01' \
            + bytes([1, 0, 5]) + struct.pack('>h', 77)
        form = _form({3: rec})
        w = [0] * 640
        w[H.BANK2 + 9] = 3                                   # formation id through a variable
        e = H.script_encount(w, bytes(0x40), 0, _op(9, 4, 1, 2, 12, 12, 2, indirect=(0,)),
                             form, 0, 4)
        self.assertEqual(e.formation_id, 3)
        self.assertEqual(e.start_flags, 0x10 | 2)            # escape forbidden, sneak attack
        self.assertEqual(e.encounter_flags, 2 | 4)           # defeat allowed, keep BGM
        f = e.formation
        self.assertTrue(f.found and f.auto_off)
        self.assertEqual((f.script, f.enemies), (1001, [(7, 10, 20, 0), (8, 30, 40, 1)]))
        self.assertEqual(f.party, [[5, 77], [-1, 0], [-1, 0], [-1, 0]])

    def test_signed_operands(self):
        e = H.script_encount([0] * 640, bytes(0x40), 0, _op(0, 0, 0, 0, 0x8001, 0, 1),
                             _form({0: bytes(5)}), 0, 4)
        self.assertEqual(e.bgm, -0x7fff)

    def test_apply_to_battle(self):
        from ffd.battle import actor as A
        rec = bytes([0]) + struct.pack('>h', 55) + bytes([1]) + struct.pack('>hhh', 4, 1, 2) + b'\x00\x00'
        e = H.script_encount([0] * 640, bytes(0x40), 0, _op(0, 0, 0, 1, 9, 3, 1), _form({0: rec}), 0, 4)
        bt = A.Battle(A.Rng([0]))
        bt.drop_count = 5
        H.apply_encounter(bt, e)
        self.assertEqual((bt.formation, bt.formation_script, bt.start_flags, bt.battle_bgm, bt.drop_count),
                         ([[4, 1, 2, 0]], 55, 1, 9, 0))


class TestBattlePause(unittest.TestCase):
    def test_round_trip(self):
        """0x40000 → … → the reload of the same map with a battle_end trigger."""
        p = H.Pause(mode=H.BP_INIT, efc_type=2, efc_frames=3, play=3, map_id=101, game_mode=3,
                    efc_bytes={0x18: 1, 0x19: 9}, links={('mgr', 0): 'E', ('mgr', 1): 'E'})
        seen = []
        for _ in range(12):
            H.mode_battle_pause(p)
            if p.next_mode != p.mode:
                seen.append(p.next_mode)
                p.mode = p.next_mode
            if p.mode == H.BP_MAIN and p.req_mode == 4 and p.game_mode == 3 and p.return_mode == 3:
                p.game_mode = 4                              # the battle runs …
            elif p.mode == H.BP_MAIN:
                p.game_mode = 3                              # … and EndBattle's ModeChange(3)
        self.assertEqual(seen[:4], [H.BP_INIT2, H.BP_FADE, H.BP_TO_BATTLE, H.BP_MAIN])
        self.assertIn(H.BP_END, seen)
        self.assertEqual(seen[-1], H.MODE_RELOAD)
        self.assertEqual((p.return_mode, p.return_map, p.map_change, p.triggers),
                         (3, 101, (101, -1, 0, 0, 0, 1), [8]))
        self.assertEqual(p.links[('mgr', 2)], 'E')           # the effect went back to the pool


class TestVectors(unittest.TestCase):
    def test_replay(self):
        import handover_oracle as HO
        with open(VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], 'fforacle.field.handover/1')
        fams = {v['family'] for v in data['vectors']}
        self.assertEqual(fams, {'getref', 'encount', 'pause'})
        bad = [(i, HO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not HO.replay(v)[0]]
        self.assertEqual(bad, [])

    def test_retail_trailing_byte_is_ignored(self):
        # Retail op 0x50 packets are 23 bytes; the last byte is never read (ARM:
        # tools/handover_oracle.py trailing).  The model must agree on every stored vector.
        import handover_oracle as HO
        self.assertEqual(len(HO.RETAIL_OP50), 23)
        with open(VECTORS) as fh:
            vectors = [v for v in json.load(fh)['vectors'] if v['family'] == 'encount']
        self.assertTrue(vectors)
        for i, v in enumerate(vectors):
            for tail in (b'\x00', b'\xff'):
                st = dict(v['state'], op=(bytes.fromhex(v['state']['op']) + tail).hex())
                with self.subTest(vector=i, tail=tail):
                    self.assertEqual(HO.diff_one(HO.MODEL['encount'](st), v['expect']), [])


OBB = os.environ.get('FFD_PROPER_OBB') or os.path.join(os.path.dirname(os.path.dirname(HERE)),
                                                       'Android', 'proper_obb')


@unittest.skipUnless(os.path.isfile(os.path.join(OBB, 'field_constant.dat')),
                     'needs your extracted OBB (Android/proper_obb)')
class TestRetailCensus(unittest.TestCase):
    """DATA tier: how retail starts battles (ffd.field.census, §8.20.1)."""

    @classmethod
    def setUpClass(cls):
        from ffd.android_export.ffsmith_bake import _FolderFiles
        from ffd.field import census as C
        cls.C, cls.files = C, _FolderFiles(OBB)

    def test_one_launcher(self):
        sites = self.C.op50_sites(self.files)
        self.assertEqual([k[:3] for k in sites], [(10000, 257, 11)])
        op = bytes.fromhex(next(iter(sites))[3])
        self.assertEqual([(op[1 + 3 * k], op[2 + 3 * k] << 8 | op[3 + 3 * k]) for k in range(7)],
                         [(1, k) for k in range(7)])          # bank-2 vars 0..6

    def test_field_constant_battle_variables(self):
        with open(os.path.join(OBB, 'field_constant.dat'), 'rb') as fh:
            fc = fh.read()
        self.assertEqual(list(fc[0x29:0x2f]), [10, 11, 12, 13, 14, 60])

    def test_calls(self):
        calls = self.C.battle_calls(self.files)
        s = self.C.summarize(calls)
        self.assertGreater(s['sites'], 300)
        self.assertGreater(s['escape forbidden (flags bit0 clear)'], s['escape allowed'])


HAZARD_VECTORS = os.path.join(HERE, 'fixtures', 'field_hazard_vectors.json')


class TestFieldHazards(unittest.TestCase):
    """Field poison / damage floors (ffd/field/hazards.py; field_constant.md §2.6)."""

    def _fc(self, **kw):
        fc = bytearray(0x90)
        for k, v in kw.items():
            fc[int(k[1:], 16)] = v
        return bytes(fc)

    def test_poison_interval_and_damage(self):
        from ffd.field import hazards as HZ
        fc = self._fc(b2f=16, b85=4, b83=10)
        words = [0] * 64
        party = [HZ.Member(50, 120, 1), HZ.Member(5, 100, 0), None, HZ.Member(3, 100, 1)]
        for steps, want in ((0, False), (3, False), (4, True), (6, False), (8, True)):
            words[16] = steps
            self.assertEqual(HZ.is_damaged_poison(fc, words, party), want, steps)
        hooks = []
        HZ.damaged_poison(fc, party, hooks)
        self.assertEqual([m and m.hp for m in party], [38, 5, None, 1])   # never KO
        self.assertEqual(len(hooks), 2)

    def test_floor_uses_current_hp(self):
        from ffd.field import hazards as HZ
        fc = self._fc(b84=4)
        party = [HZ.Member(100, 200, 0), HZ.Member(0, 200, 0x80), HZ.Member(80, 90, 0x2000)]
        self.assertTrue(HZ.is_damaged_floor(True, True, party))
        self.assertFalse(HZ.is_damaged_floor(True, False, party))
        HZ.damaged_floor(fc, party)
        self.assertEqual([m.hp for m in party], [75, 0, 80])            # KO / bit13 skipped

    def test_vectors(self):
        import field_oracle as FO
        with open(HAZARD_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], 'fforacle.field.hazards/1')
        self.assertEqual({v['family'] for v in data['vectors']}, {'poison', 'floor', 'sethp'})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


VM_VECTORS = os.path.join(HERE, 'fixtures', 'field_vm_vectors.json')


class TestFieldVM(unittest.TestCase):
    """The event VM's variables / flags / references (ffd/field/vm_vars.py; events.md)."""

    def test_pages(self):
        from ffd.field import vm_vars as VM
        m = VM.FieldMem()
        m.w32(VM.PAGE_REG, 3)
        VM.set_variable(m, 1, 5, 77)
        self.assertEqual(m.r32(0xea2c + 3 * 0x140 + 20), 77)
        VM.set_flag(m, 3, 40, True)
        self.assertEqual(m.r32(0xe614 + 3 * 0x40 + 4), 1 << 8)
        VM.set_variable(m, 5, 2, 0x1ff)                 # >= 0xff: the default page
        m.w32(VM.PAGE_DEFAULT, 0)
        VM.set_variable(m, 5, 2, 0x100)
        self.assertEqual(m.page(), 0)

    def test_calc_and_flags(self):
        from ffd.field import vm_vars as VM
        m = VM.FieldMem()
        self.assertEqual(VM._s32(VM.calculate(m, -7, 5, 2)), -1)       # C remainder
        self.assertEqual(VM.calculate(m, 5, 4, 0), 0)
        self.assertEqual(m.prints, 1)
        VM.set_reference_flag(m, 0, 3, 2)
        VM.set_reference_flag(m, 0, 3, 2)
        self.assertEqual(VM.is_flag_enabled(m, 0, 3), 0)

    def test_script_if_jumps_when_false(self):
        from ffd.field import vm_vars as VM
        m = VM.FieldMem()
        op = bytearray(26)
        op[0], op[3], op[0xd] = 0x3d, 9, 9                              # immediate vs immediate
        op[8:12] = (5).to_bytes(4, 'big'); op[0x12:0x16] = (5).to_bytes(4, 'big')
        op[0x18:0x1a] = (7).to_bytes(2, 'big')
        self.assertIsNone(VM.script_if(m, bytes(op)))                     # 5 == 5 holds
        op[0x16:0x18] = (1).to_bytes(2, 'big')
        self.assertEqual(VM.script_if(m, bytes(op)), 7)                   # 5 != 5 fails: jump

    def test_vectors(self):
        import field_oracle as FO
        with open(VM_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], 'fforacle.field.vm/1')
        self.assertEqual({v['family'] for v in data['vectors']}, {'var', 'flag', 'ref', 'calc', 'if'})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


SUBREF_VECTORS = os.path.join(HERE, 'fixtures', 'field_subref_vectors.json')


class TestFieldSubrefs(unittest.TestCase):
    """GetReferenceParty / Item / Etc / MapPosition (ffd/field/references.py; events.md)."""

    def test_player_position_packing(self):
        from ffd.field import references as RF
        w = RF.World(player={0xc: 17, 0x10: 42, 8: 2}, map_id=101)
        v = RF.get_reference_party(w, 0, 1, 0)
        self.assertEqual(v, 17 | 42 << 8 | 2 << 20)
        self.assertEqual(RF.unpack_position(v), (2, 17, 42))
        self.assertEqual([RF.get_reference_party(w, 0, 1, i) for i in (1, 2, 3, 5)], [17, 42, 2, 101])

    def test_play_time_at_15_per_second(self):
        from ffd.field import references as RF
        t = ((3 * 60 + 25) * 60 + 7) * 15            # 3 h 25 min 7 s
        w = RF.World(play_time=t)
        self.assertEqual([RF.get_reference_etc(w, 0, 0, i) for i in (3, 4, 5)], [3, 25, 7])

    def test_vectors(self):
        import field_oracle as FO
        with open(SUBREF_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], 'fforacle.field.vm/1')
        self.assertEqual({v['state']['call'][0] for v in data['vectors']}, {5, 7, 0xb, 0xe})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


OP_VECTORS = os.path.join(HERE, 'fixtures', 'field_op_vectors.json')


class TestFieldPartyOps(unittest.TestCase):
    """Event ops 0x07 / 0x08 / 0x10–0x13 (ffd/field/party_ops.py; events.md)."""

    def _party(self):
        from ffd.field import hazards as HZ
        return [HZ.Member(hp=0, max_hp=500, status=0x80 | 0x1, mp=5, max_mp=80),
                HZ.Member(hp=300, max_hp=400, status=0x2 | 0x4, mp=0, max_mp=50)] + [None] * 6

    def test_full_heal_all(self):
        from ffd.field import party_ops as PO, vm_vars as VM
        p = self._party()
        PO.run_op(VM.FieldMem(), bytes([0x13, 0xff]), p, [3, 7] + [-1] * 6, [])
        self.assertEqual([(m.hp, m.mp, m.status) for m in p[:2]], [(500, 80, 0), (400, 50, 0x2)])  # bit1 survives

    def test_condition_repair(self):
        from ffd.field import party_ops as PO, vm_vars as VM
        p = self._party()
        PO.run_op(VM.FieldMem(), bytes([0x12, 0x09, 0, 0x20, 0xff]), p, [3, 7] + [-1] * 6, [])
        self.assertEqual([(m.hp, m.status) for m in p[:2]], [(1, 0), (300, 0)])

    def test_hp_by_character_id(self):
        from ffd.field import party_ops as PO, vm_vars as VM
        p = self._party()
        PO.run_op(VM.FieldMem(), bytes([0x10, 0x00, 7, 0xff, 0xf6]), p, [3, 7] + [-1] * 6, [])  # chara 7: -10
        self.assertEqual(p[1].hp, 290)

    def test_vectors(self):
        import field_oracle as FO
        with open(OP_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], 'fforacle.field.vm/1')
        codes = {bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}
        self.assertEqual(codes, {0x07, 0x08, 0x10, 0x11, 0x12, 0x13})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


PARTY_VECTORS = os.path.join(HERE, 'fixtures', 'field_party_vectors.json')
SIDE_VECTORS = os.path.join(HERE, 'fixtures', 'field_side_vectors.json')
VMOP_VECTORS = os.path.join(HERE, 'fixtures', 'field_vmop_vectors.json')
PROG_VECTORS = os.path.join(HERE, 'fixtures', 'field_prog_vectors.json')
FLOW_VECTORS = os.path.join(HERE, 'fixtures', 'field_flow_vectors.json')
DIALOG_VECTORS = os.path.join(HERE, 'fixtures', 'field_dialog_vectors.json')
PDATA_VECTORS = os.path.join(HERE, 'fixtures', 'field_pdata_vectors.json')


class TestFieldPartyTable(unittest.TestCase):
    """Event ops 0x14 / 0x17 / 0x18 on the party table (ffd/field/party_ops.py; events.md)."""

    def _ps(self, slots, down=()):
        from ffd.field import hazards as HZ, party_ops as PO
        members = {}
        for i in range(24):
            mb = HZ.Member(hp=0 if i in down else 100, max_hp=0, status=0x80 if i in down else 0)
            mb.value = 0
            members[i] = mb
        return PO.PartyState(slots, members)

    def test_join_takes_first_empty_slot(self):
        from ffd.field import party_ops as PO, vm_vars as VM
        ps = self._ps([3, 5, -1, -1, -1, -1, -1, -1])
        PO.run_party_op(VM.FieldMem(), bytes([0x18, 1, 0, 9, 1, 2, 0]), ps)       # chara 9 joins, value 2
        self.assertEqual(ps.slots[:3], [3, 5, 9])
        self.assertEqual(ps.members[9].value, 2)

    def test_member_away_revives_everyone(self):
        from ffd.field import party_ops as PO, vm_vars as VM
        ps = self._ps([3, 5, -1, -1, -1, -1, -1, -1], down=(5,))
        PO.run_party_op(VM.FieldMem(), bytes([0x18, 1, 0, 3, 0, 0, 0]), ps)       # chara 3 leaves
        self.assertEqual(ps.slots[:2], [-1, 5])
        self.assertEqual((ps.members[5].status, ps.members[5].hp), (0, 1))

    def test_empty_party_control_pos_is_0(self):
        self.assertEqual(self._ps([-1] * 8).control_pos(), 0)

    def test_vectors(self):
        import field_oracle as FO
        with open(PARTY_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual({bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}, {0x14, 0x17, 0x18})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldSideSwitch(unittest.TestCase):
    """Event op 0x71: party side / item bag switch (ffd/field/party_ops.py; events.md)."""

    def test_side_and_bag(self):
        from ffd.field import party_ops as PO
        ss = PO.SideState(0, [[0, 6, -1, 7] + [-1] * 4, [-1, 4] + [-1] * 6, [-1] * 8], 0)
        PO.run_side_op(bytes([0x71, 3, 1, 1]), ss)
        self.assertEqual((ss.side, ss.bag), (1, 1))
        self.assertEqual(ss.hooks, [('FieldClass::SetControlMember', 1)])   # side 1's first member
        self.assertEqual(ss.bag_ptrs, [PO.BAG_IDS + PO.BAG_STRIDE, PO.BAG_COUNTS + PO.BAG_STRIDE])
        PO.run_side_op(bytes([0x71, 1, 2, 0]), ss)                          # empty side: slot 0
        self.assertEqual((ss.side, ss.bag, ss.hooks[-1][1]), (2, 1, 0))
        PO.run_side_op(bytes([0x71, 0xfc, 0, 0]), ss)                       # other flag bits: nothing
        self.assertEqual((ss.side, ss.bag), (2, 1))

    def test_vectors(self):
        import field_oracle as FO
        with open(SIDE_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual({bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}, {0x71})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldVMOps(unittest.TestCase):
    """VM data ops 0x03 / 0x04 / 0x06 / 0x3f / 0x40 / 0x5e / 0x6b / 0x6e / 0x70 through
    MoveScript (ffd/field/vm_ops.py; events.md "VM data ops")."""

    def _m(self):
        from ffd.field import vm_vars as VM
        return VM, VM.FieldMem()

    def test_bulk_set_vars(self):
        from ffd.field import vm_ops as VO
        VM, m = self._m()
        op = bytes([0x6b, 2, 2]) + (3).to_bytes(2, 'big') + (77).to_bytes(4, 'big') + \
            (5).to_bytes(2, 'big') + (-1 & 0xffffffff).to_bytes(4, 'big')
        VO.run_vm_op(m, op, [0] * 16, {})
        self.assertEqual((VM.get_variable(m, 2, 3), VM._s32(VM.get_variable(m, 2, 5))), (77, -1))
        before = bytes(m.fc)
        VO.run_vm_op(m, bytes([0x6b, 6, 1, 0, 1, 0, 0, 0, 9]), [0] * 16, {})    # bank 6: nothing
        self.assertEqual(bytes(m.fc), before)

    def test_timer_and_jumps(self):
        from ffd.field import vm_ops as VO
        VM, m = self._m()
        VO.run_vm_op(m, bytes([0x06, 0, 1, 1, 0, 0, 2, 0, 30]), [0] * 16, {})   # 2 min 30 s, shown, down
        self.assertEqual(m.r32(VO.TIMER), 2 * 900 + 30 * 15)
        self.assertEqual(m.fc[0], 0x8 | 0x4 | 0x2)
        fr = [0] * 16
        VO.run_vm_op(m, bytes([0x40, 3, 0, 10, 0, 20, 0, 30]), fr, {}, rand=lambda n: 2)
        self.assertEqual(fr[4:7], [1, 30, 0])

    def test_dungeon_reset_and_app_flags(self):
        from ffd.field import vm_ops as VO
        VM, m = self._m()
        gcw = {VO.APP_FLAGS: 0xffff0000}
        VO.run_vm_op(m, bytes([0x5e, 0, 0, 1, 0, 4, 0, 2, 0, 3]), [0] * 16, gcw)
        self.assertEqual([gcw[VO.DUNGEON + 4 * j] for j in range(4)], [1, 2, 3, 4])   # a, b, c, d
        VO.run_vm_op(m, bytes([0x70, 0, 5, 0xff, 0xff]), [0] * 16, gcw)             # bits 0..10 only
        self.assertEqual(gcw[VO.APP_FLAGS], 0xffff0005)

    def test_vectors(self):
        import field_oracle as FO
        with open(VMOP_VECTORS) as fh:
            data = json.load(fh)
        codes = {bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}
        self.assertEqual(codes, {0x03, 0x04, 0x06, 0x3f, 0x40, 0x5e, 0x6b, 0x6e, 0x70})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldProgOps(unittest.TestCase):
    """Progression ops 0x09 / 0x0b / 0x0d / 0x0e / 0x6d / 0x73 / 0x7c (progression_ops.py)."""

    def _gc(self):
        from ffd.field import progression_ops as PG
        return PG, bytearray(0x50000)

    def test_learn_and_jp(self):
        from ffd.field import vm_vars as VM
        PG, gc = self._gc()
        fm, p = VM.FieldMem(), None
        p = PG.Prog()
        m3 = PG.MEMBER_BASE + 3 * PG.MEMBER_SIZE
        PG.run_prog_op(gc, fm, bytes([0x0e, 3, 0, 9, 1]), p)               # member 3 learns magic 9
        self.assertEqual(gc[m3 + PG.M_MAGIC + 1], 0x02)
        PG.run_prog_op(gc, fm, bytes([0x6d, 0, 25, 1]), p)                 # LearnJob 25: ignored
        self.assertEqual(bytes(gc[PG.JOBS_MASK:PG.JOBS_MASK + 4]), bytes(4))
        gc[m3 + PG.M_ENABLE] = 1
        PG.run_prog_op(gc, fm, bytes([0x73, 0, 3, 200]), p)
        PG.run_prog_op(gc, fm, bytes([0x73, 1, 0, 200]), p)                 # everyone; clamps
        self.assertEqual(int.from_bytes(gc[m3 + PG.M_JP:m3 + PG.M_JP + 4], 'little'), 255)
        m4 = PG.MEMBER_BASE + 4 * PG.MEMBER_SIZE
        self.assertEqual(int.from_bytes(gc[m4 + PG.M_JP:m4 + PG.M_JP + 4], 'little'), 0)   # not enabled

    def test_hands_rule(self):
        import struct
        from ffd.field import vm_vars as VM
        PG, gc = self._gc()
        m = PG.MEMBER_BASE
        struct.pack_into('<H', gc, PG.ITEM_FLAGS + 0x60 * 5, 1)             # item 5 two-handed
        struct.pack_into('<h', gc, m + PG.M_EQUIP, 5)                        # held in hand 0
        p = PG.Prog(equip_result=lambda *a: 0)
        PG.run_prog_op(gc, VM.FieldMem(), bytes([0x09, 1, 1, 0, 0, 0, 0, 7]), p)   # item 7 → hand 1
        self.assertEqual(struct.unpack_from('<2h', gc, m + PG.M_EQUIP), (0, 7))
        self.assertEqual(p.hooks, [('MenuClass::Equip', 7, 1, 0), ('GameClass::AddItem', 7, -1),
                                   ('MenuClass::UnEquip', 0, 0)])

    def test_vectors(self):
        import field_oracle as FO
        with open(PROG_VECTORS) as fh:
            data = json.load(fh)
        codes = {bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}
        self.assertEqual(codes, {0x09, 0x0b, 0x0d, 0x0e, 0x6d, 0x73, 0x7c})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldFlowOps(unittest.TestCase):
    """Flow / wait / audio ops (ffd/field/flow_ops.py; events.md)."""

    def test_call_wait_and_bgm(self):
        from ffd.field import flow_ops as FL, vm_vars as VM
        m, hooks, fr = VM.FieldMem(), [], [0] * 17
        FL.run_flow_op(m, bytes([0x66, 0, 0, 1, 1, 0, 3]), fr, hooks, lambda e: 7 if e == 257 else -1)
        self.assertEqual(fr[7:11], [1, 7, 3, 0])
        FL.run_flow_op(m, bytes([0x34, 1, 1, 0, 60]), fr, hooks)
        self.assertEqual(fr[0xb:0x11], [1, 0xb, 60, 1, FL.NEXT_MODE, 0])
        FL.run_flow_op(m, bytes([0x35, 0, 0, 100]), fr, hooks)            # id >= 100: nothing
        FL.run_flow_op(m, bytes([0x35, 0, 0, 12]), fr, hooks)
        self.assertEqual(m.r32(FL.BGM_NOW), 12)
        self.assertEqual([h for h in hooks if h[0].endswith('ReserveBGM')], [('SoundCtrlClass::ReserveBGM', 12, 0)])
        FL.run_flow_op(m, bytes([0x57]), fr, hooks)
        self.assertEqual(fr[4:7], [4, 0, 0])

    def test_vectors(self):
        import field_oracle as FO
        with open(FLOW_VECTORS) as fh:
            data = json.load(fh)
        self.assertGreaterEqual(len({bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}), 15)
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldDialogOps(unittest.TestCase):
    """Dialog and menu ops (ffd/field/dialog_ops.py; events.md)."""

    def test_choice_and_map_name(self):
        from ffd.field import dialog_ops as DG, vm_vars as VM
        m, fr, d = VM.FieldMem(), [0] * 17, DG.Dialog()
        fr[3] = 6
        DG.run_dialog_op(m, bytes([0x3c, 0, 2, 0, 1, 0, 10, 0, 2, 0, 20]), fr, d)
        params = [h[1:] for h in d.hooks if h[0] == 'FieldClass::SetDivergeParam']
        self.assertEqual(params, [(0, 1, 10), (1, 2, 20), (2, -1, 7)])          # cancel → next block
        self.assertEqual(fr[0xb:0x11], [1, 5, 0, 1, 0x20101, 1])
        DG.run_dialog_op(m, bytes([0x02, 1, 0, 42]), fr, d)
        self.assertEqual((m.r32(DG.MAP_NAME_ID), m.fc[DG.MAP_NAME_SHOWN]), (42, 1))
        self.assertEqual(DG.message_arg6(7), (1 << 2) | (0x10 << 1))

    def test_vectors(self):
        import field_oracle as FO
        with open(DIALOG_VECTORS) as fh:
            data = json.load(fh)
        self.assertGreaterEqual(len({bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}), 17)
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


class TestFieldPartyDataOps(unittest.TestCase):
    """Party-data ops 0x6f / 0x7b / 0xab / 0x74 (ffd/field/party_data_ops.py)."""

    def test_merge(self):
        import struct
        from ffd.field import party_data_ops as PD, vm_vars as VM
        gc = bytearray(0x50000)
        struct.pack_into('<iii', gc, PD.GIL, 99_999_000, 500, 700)
        struct.pack_into('<i', gc, PD.BAG_QTY + 4 * 7, 90)                        # bag 0: 90 × item 7
        struct.pack_into('<i', gc, PD.BAG_QTY + PD.BAG_STRIDE + 4 * 7, 30)        # bag 1: 30 × item 7
        struct.pack_into('<i', gc, PD.BAG_QTY + 2 * PD.BAG_STRIDE + 4 * 3, 2)     # bag 2: 2 × item 3
        gc[PD.ITEMS + PD.ITEM_SIZE * 3 + 0x10] = 5
        gc[PD.ITEMS + PD.ITEM_SIZE * 7 + 0x10] = 5
        struct.pack_into('<h', gc, PD.ITEMS + PD.ITEM_SIZE * 7 + 0x38, -1)          # sorts first
        gc[PD.MAGIC_TAB + 0x20] = 0x81
        PD.run_pdata_op(gc, VM.FieldMem(), bytes([0x6f]), [])
        self.assertEqual(struct.unpack_from('<iii', gc, PD.GIL), (99_999_999, 0, 0))
        self.assertEqual(struct.unpack_from('<i', gc, PD.BAG_QTY + 4 * 7)[0], 99)
        self.assertEqual(struct.unpack_from('<3i', gc, PD.BAG_LIST), (7, 3, 0))
        self.assertEqual((gc[PD.MAGIC_TAB], gc[PD.MAGIC_TAB + 0x20]), (0x81, 0))

    def test_memory_clamp(self):
        import struct
        from ffd.field import party_data_ops as PD, vm_vars as VM
        gc, hooks = bytearray(0x50000), []
        PD.run_pdata_op(gc, VM.FieldMem(), bytes([0x7b, 2, 1, 0, 3]), hooks)       # memory 1 := 3 → 10
        PD.run_pdata_op(gc, VM.FieldMem(), bytes([0x7b, 0, 2, 1, 0x2c]), hooks)    # memory 2 += 300 → 255
        self.assertEqual(struct.unpack_from('<3i', gc, PD.MEMORY), (0, 10, 255))
        self.assertEqual(len(hooks), 16)

    def test_vectors(self):
        import field_oracle as FO
        with open(PDATA_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual({bytes.fromhex(v['state']['op'])[0] for v in data['vectors']}, {0x6f, 0x7b, 0xab, 0x74})
        bad = [(i, FO.replay(v)[1][:2]) for i, v in enumerate(data['vectors']) if not FO.replay(v)[0]]
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
