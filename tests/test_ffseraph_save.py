"""FFSeraph native save (*.ffsave) reader/writer: ffd/formats/ffseraph_save.py.

Synthetic files only. Cross-check against files written by FFSeraph itself when
$FFSERAPH_SAVE_DIR holds *.ffsave files with their tools/ffsave_dump output
(*.ffsave.cpp.txt) beside them.
"""
import copy
import glob
import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ffd.formats import ffseraph_save as F
from ffd.saves_view.catalog import MapRecord
from ffd.saves_view.model import edit_native, story_entries, transfer_member
from ffd.services.tables import Row
from tools import ffsave_edit as CLI


def synthetic() -> bytes:
    def member(name, hp, mp):
        img = bytearray(F.MEMBER_SIZE)
        img[:len(name)] = name.encode()
        img[0x34] = 1
        struct.pack_into('<i', img, 0x38, 120)
        for off, v in ((0x118, hp), (0x11c, mp), (0x1f0, 100), (0x1f4, 30)):
            struct.pack_into('<i', img, off, v)
        return img.hex()
    counts = [[0] * 640 for _ in range(3)]
    slots = [[0] * 640 for _ in range(3)]
    counts[0][1], slots[0][1] = 5, 1
    d = {'format': 1, 'extensions': [],
         'meta': {'kind': 'normal', 'engine': '0.1.205', 'game_data': 1, 'artwork': 2, 'saved_at': 3, 'frames': 9000,
                  'map': 1, 'layer': 0, 'x': 66, 'y': 84, 'direction': 1, 'facing': 1, 'debug_profile': 0, 'leader': 'Alpha'},
         'bank': {'base_page': 0, 'page': 0, 'story': 0, 'language': 1, 'message_bank': 0,
                  'flags1': [[0] * 16 for _ in range(6)], 'flags2': [0] * 3, 'flags3': [[0] * 16 for _ in range(6)],
                  'flags4': [0] * 6, 'flags5': 0, 'vars1': [[0] * 80 for _ in range(6)], 'vars3': [0] * 24,
                  'vars4': [[0] * 8 for _ in range(6)]},
         'bags': {'active': 0, 'counts': counts, 'slots': slots},
         'gil': {'side': 0, 'wallets': [300, 0]},
         'party': {'active': 0, 'groups': [[0, 1, -1, -1, -1, -1, -1, -1], [-1] * 8, [-1] * 8]},
         'members': [{'id': 0, 'image': member('Alpha', 80, 20)}, {'id': 1, 'image': member('Beta', 100, 30)}],
         'names': ['Alpha', 'Beta'],
         'pers': {'learned_jobs': 1, 'config': dict.fromkeys(F.CONFIG_NAMES, 0),
                  'shared_abilities': ['00' * 16] * 2, 'shared_magic': ['00' * 32] * 2, 'bag_side': 0,
                  'recollect': [10] * 5, 'rates': {'experience': 100, 'gil': 100, 'ap': 100}},
         'world': {'dungeon': None, 'dungeon_raw': [0] * 4, 'mini_map': [0, 0, 0]},
         'random': {'index': 624, 'state': '01' * 2496, 'draws': 7, 'battle_draws': 3},
         'profiles': {'legacy_frequency_waits': 0, 'legacy_relative_waits': 0, 'legacy_teleport': 0, '_reserved': 0}}
    return F.encode(d)


def rehash(raw: bytes) -> bytes:
    b = bytearray(raw)
    b[24:32] = struct.pack('<Q', F.fnv64(bytes(b[:24]), bytes(b[32:])))
    return bytes(b)


def recovery():
    data = F.decode(synthetic())
    data['meta']['map_name_id'] = 167
    data['map_entry'] = {
        'request': [1005, -1, 0, 0, 1, 0], 'generation': 3, 'flags0': [1, 2, 3, 4],
        'vars0': [-7] + [0] * 127, 'appearance_observers': 17, 'battle_result_flags': 0x600,
        'music_bank': 1, 'music_id': 21, 'music_started': 5000, 'has_music_stop': 0, 'music_stop_frame': 3,
    }
    return data


class TestFormat(unittest.TestCase):
    def setUp(self):
        self.raw = synthetic()

    def test_lossless(self):
        d = F.decode(self.raw)
        self.assertEqual(F.encode(d, self.raw), self.raw)
        self.assertEqual(F.encode(d), self.raw)

    def test_move_member_between_parties_is_atomic_and_updates_leader(self):
        save = F.NativeSaveFile(self.raw)
        edit_native(save, 'transfer_party_member', 0, 1, 0)
        result = F.decode(save.data)
        self.assertEqual(result['party']['groups'][0][:2], [-1, 1])
        self.assertEqual(result['party']['groups'][1][0], 0)
        self.assertEqual(result['meta']['leader'], 'Beta')
        self.assertEqual(result['random'], F.decode(self.raw)['random'])
        before = save.data
        with self.assertRaisesRegex(F.SaveEditError, 'at least one'):
            edit_native(save, 'transfer_party_member', 0, 1, 1)
        self.assertEqual(save.data, before)

    def test_move_member_refuses_a_full_destination(self):
        party = {'active': 0, 'groups': [[0, 1, -1, -1, -1, -1, -1, -1],
                                        [2, 3, 4, 5, 6, -1, -1, -1], [-1] * 8]}
        before = copy.deepcopy(party)
        with self.assertRaisesRegex(F.SaveEditError, 'five'):
            transfer_member(party, 0, 1, 0)
        self.assertEqual(party, before)

    def test_raise_job_cap_only_changes_cap_and_original_jp_cost(self):
        data = F.decode(self.raw)
        data['pers']['learned_jobs'] |= 1 << 2
        image = bytearray.fromhex(data['members'][0]['image'])
        image[0x32] = 1  # Light
        image[0xbc] = 1  # Job system enabled
        image[0xc0] = 2  # JP
        image[0xc4 + 2] = 3
        image[0xd8 + 2] = 18
        data['members'][0]['image'] = image.hex()
        save = F.NativeSaveFile(F.encode(data))
        catalog = SimpleNamespace(job_progression={2: SimpleNamespace(id=2, ap_enabled=True, side_mask=3)})
        with self.assertRaises(F.SaveEditError):
            edit_native(save, 'raise_job_cap', 0, 2, 3, catalog)
        self.assertEqual(save.data, F.encode(data))
        edit_native(save, 'raise_job_cap', 0, 2, 2, catalog)
        image[0xc0] = 0
        image[0xd8 + 2] = 20
        data['members'][0]['image'] = image.hex()
        self.assertEqual(save.data, F.encode(data))
        with self.assertRaisesRegex(F.SaveEditError, 'cannot raise'):
            edit_native(save, 'raise_job_cap', 0, 2, 1, catalog)

    def test_new_party_edits_reject_recovery(self):
        save = F.NativeSaveFile(F.encode(recovery()))
        with self.assertRaisesRegex(F.SaveEditError, 'ordinary save'):
            edit_native(save, 'transfer_party_member', 0, 1, 0)

    def test_rejects_damage(self):
        for bad in (self.raw[:len(self.raw) // 2], self.raw[:20], self.raw + b'\0',
                    b'XFSV' + self.raw[4:], self.raw[:-3] + bytes([self.raw[-3] ^ 1]) + self.raw[-2:]):
            with self.assertRaises(F.FFSeraphSaveError):
                F.decode(bad)
        future = bytearray(self.raw)
        future[4] = 2
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'newer'):
            F.decode(rehash(bytes(future)))

    def test_extensions(self):
        d = F.decode(self.raw)
        d['_order'].append('ZZZZ')
        d['extensions'].append({'id': 'ZZZZ', 'flags': 0, 'hex': '010203'})
        raw = F.encode(d)
        back = F.decode(raw)
        self.assertEqual(back['extensions'], [{'id': 'ZZZZ', 'flags': 0, 'hex': '010203'}])
        self.assertEqual(F.encode(back, raw), raw)
        required = bytearray(raw)
        at = raw.index(b'ZZZZ')
        required[at + 4] = 1
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'newer'):
            F.decode(rehash(bytes(required)))

    def test_rejects_values(self):
        for edit in (lambda d: d['members'][0].__setitem__('id', 30), lambda d: d['meta'].__setitem__('map', 99999),
                     lambda d: d['bags']['counts'][0].__setitem__(1, 500), lambda d: d['gil']['wallets'].__setitem__(0, -5),
                     lambda d: d['party']['groups'][0].__setitem__(1, 0), lambda d: d['meta'].__setitem__('kind', 'other'),
                     lambda d: d['random'].__setitem__('index', 900), lambda d: d['bank'].__setitem__('page', 9)):
            d = F.decode(self.raw)
            edit(d)
            with self.assertRaises((F.FFSeraphSaveError, ValueError)):
                F.encode(d)

    def test_current_field_recovery_round_trip(self):
        data = recovery()
        raw = F.encode(data)
        decoded = F.decode(raw)
        self.assertEqual(decoded['map_entry'], data['map_entry'])
        self.assertEqual(decoded['meta']['map_name_id'], 167)
        self.assertEqual(decoded['extensions'], [])
        self.assertEqual(F.encode(decoded, raw), raw)
        data['map_entry']['generation'] = data['meta']['frames'] + 2
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'Recovery map entry'):
            F.encode(data)

    def test_optional_map_name_and_reserved_bytes_round_trip(self):
        data = F.decode(self.raw)
        data['meta'].update(map_name_id=167, _reserved=[4, 90])
        data['_order'].insert(0, 'MPNM')
        data['_reserved'] = 42
        data['_chunk_flags'] = {'MPNM': 2}
        raw = F.encode(data)
        decoded = F.decode(raw)
        self.assertEqual(decoded, data)
        self.assertEqual(F.encode(decoded, raw), raw)

    def test_current_native_extensions_round_trip(self):
        data = F.decode(self.raw)
        data['entry_members'] = 129
        data['third_bag'] = {'wallet': 700, 'abilities': '00' * 16, 'magic': '01' * 32}
        data['gil']['side'] = 2
        actor = bytearray(349)
        struct.pack_into('<i', actor, 4, -1)
        data['field_resume'] = {'look_actor_slot': 0, 'control_member': 0,
                                'actors': [actor.hex()]}
        raw = F.encode(data)
        save = F.NativeSaveFile(raw)
        exported = save.decode(0)
        self.assertEqual(exported['entry_members'], 129)
        self.assertIn('gil 700', save.summary(0))
        save.encode(0, exported)
        self.assertEqual(save.data, raw)
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
            save.restore_active_party()
        data['field_resume']['actors'] *= 2
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'actor slots'):
            F.encode(data)

    def test_current_session_keyboard_flags_and_clear_save(self):
        payload = ('FFSERAPH_SESSION 1 0.1.328 10 25 9002 1 -1 0 2\n'
                   '0 2 1006632960 0 0 ""\n29 1 0 0 1 ""\n')
        self.assertEqual(F.decode_session(payload)['ticks'], 2)

    def test_dash_suspend_round_trips_through_editor(self):
        data = F.decode(self.raw)
        payload = 'FFSERAPH_SESSION 1 0.1.263 10 25 9002 1 -1 0 1\n0 2 35651584 0 0 ""\n'
        data['session'] = F.decode_session(payload)
        raw = F.encode(data)
        save = F.NativeSaveFile(raw)
        exported = save.decode(0)
        save.encode(0, exported)
        self.assertEqual(save.data, raw)
        self.assertEqual(exported['session']['ticks'], 2)
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'Invalid session keys'):
            F.decode_session(payload.replace('35651584', str(0x40000000)))
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
            save.restore_active_party()
        exported['members'][0]['fields']['hp'] = 0
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
            save.encode(0, exported)
        exported = save.decode(0)
        exported['gil']['wallets'][0] += 1
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
            save.encode(0, exported)
        self.assertEqual(save.data, raw)

    def test_replay_data_fingerprint_and_cli_compatibility(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'data'
            (root / 'a').mkdir(parents=True)
            kept = [('a/mon123_1.dat', b'nested'), ('a.dat', b'root'), ('mon123.dat', b'table')]
            for name, contents in kept + [('a/image.png', b'png'), ('sysanm.dat', b'art'), ('mon123_1.dat', b'art')]:
                (root / name).write_bytes(contents)
            stream = b''.join(struct.pack('<Q', len(name)) + name.encode('ascii') +
                              struct.pack('<Q', len(data)) + data for name, data in kept)
            expected = F.fnv64(stream)
            self.assertEqual(F.replay_data_fingerprint(root), expected)
            data = F.decode(self.raw)
            data['meta']['game_data'] = expected
            path = Path(directory) / 'save.ffsave'
            path.write_bytes(F.encode(data))
            self.assertEqual(CLI.main(['check-data', str(path), str(root)]), 0)
            (root / 'a.dat').write_bytes(b'changed')
            self.assertEqual(CLI.main(['check-data', str(path), str(root)]), 1)


class TestEditing(unittest.TestCase):
    def setUp(self):
        self.file = F.NativeSaveFile(synthetic())

    def edited(self, change):
        d = self.file.decode(0)
        change(d)
        self.file.encode(0, d)
        return self.file.decode(0)

    def test_allowed(self):
        d = self.edited(lambda d: (d['gil']['wallets'].__setitem__(0, 12345), d['members'][0]['fields'].__setitem__('hp', 99),
                                   d['bags']['counts'][0].__setitem__(1, 42), d['members'][1]['fields'].__setitem__('name', 'Gamma'),
                                   d['bank']['flags1'][0].__setitem__(3, 0x80)))
        self.assertEqual(d['gil']['wallets'][0], 12345)
        self.assertEqual(d['members'][0]['fields']['hp'], 99)
        self.assertEqual(d['bags']['counts'][0][1], 42)
        self.assertEqual((d['names'][1], d['members'][1]['fields']['name']), ('Gamma', 'Gamma'))
        self.assertEqual(d['bank']['flags1'][0][3], 0x80)

    def test_refused(self):
        before = self.file.data
        for change in (lambda d: d['members'][0]['fields'].__setitem__('exp', 99999),
                       lambda d: d['members'][0]['fields'].__setitem__('hp', 101),
                       lambda d: d['bags']['counts'][0].__setitem__(2, 3),
                       lambda d: d['bags']['slots'][0].__setitem__(1, 2),
                       lambda d: d['random'].__setitem__('draws', 1),
                       lambda d: d['meta'].__setitem__('frames', 1),
                       lambda d: d['pers'].__setitem__('learned_jobs', 3),
                       lambda d: d['names'].__setitem__(0, 'Other')):
            d = self.file.decode(0)
            change(d)
            with self.assertRaises(F.FFSeraphSaveError):
                self.file.encode(0, d)
        self.assertEqual(self.file.data, before)

    def test_named_edits_keep_related_fields_in_sync(self):
        edit_native(self.file, 'party', 0, 0, 1)
        edit_native(self.file, 'character', 1, 'name', 'Gamma')
        edit_native(self.file, 'character', 1, 'hp', 0)
        data = self.file.decode(0)
        self.assertEqual(data['party']['groups'][0][:2], [1, 0])
        self.assertEqual(data['meta']['leader'], 'Gamma')
        self.assertEqual(data['members'][1]['fields']['status'], 0x80)
        edit_native(self.file, 'character', 1, 'hp', 80)
        self.assertEqual(self.file.decode(0)['members'][1]['fields']['status'], 0)
        edit_native(self.file, 'story', 'flags', 4, 3, 9, 1)
        edit_native(self.file, 'story', 'vars', 1, 5, 79, -21)
        bank = self.file.decode(0)['bank']
        self.assertEqual(bank['flags4'], [0, 0, 0, 512, 0, 0])
        self.assertEqual(story_entries(bank, 'flags', 4, 3)[9], 1)
        self.assertEqual(bank['vars1'][5][79], -21)

    def test_raw_hp_updates_ko_and_restores_only_active_party(self):
        data = F.decode(self.file.data)
        data['party']['groups'][0][1] = -1
        data['party']['groups'][1][0] = 1
        active = bytearray.fromhex(data['members'][0]['image'])
        active[0x120:0x124] = (0x4004).to_bytes(4, 'little')
        data['members'][0]['image'] = active.hex()
        self.file = F.NativeSaveFile(F.encode(data))
        edits = self.file.decode(0)
        edits['members'][0]['fields']['hp'] = 0
        self.file.encode(0, edits)
        self.assertEqual(self.file.decode(0)['members'][0]['fields']['status'], 0x4084)
        self.file.restore_active_party()
        restored = F.decode(self.file.data)
        member = F.member_fields(restored['members'][0])
        self.assertEqual((member['hp'], member['mp'], member['status']), (100, 30, 0x4004))
        active = bytearray.fromhex(restored['members'][0]['image'])
        active[0x118:0x120] = bytes.fromhex(data['members'][0]['image'])[0x118:0x120]
        restored['members'][0]['image'] = active.hex()
        self.assertEqual(restored, data)

    def test_cli_restore_and_output_alias_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'save.ffsave'
            output = Path(directory) / 'restored.ffsave'
            source.write_bytes(self.file.data)
            self.assertIsNone(CLI.main(['restore-party', str(source), '-o', str(output)]))
            self.assertEqual(F.NativeSaveFile.load(output).decode(0)['members'][0]['fields']['hp'], 100)
            with self.assertRaisesRegex(SystemExit, 'different output path'):
                CLI.main(['json', str(source), '-o', str(source)])
            self.assertEqual(source.read_bytes(), self.file.data)

    def test_inventory_and_map_change(self):
        class Catalog:
            def records(self, kind):
                return {2: Row(2, 'Dagger', fields={'item_type': 1}), 3: Row(3, 'Key', fields={'item_type': 25})}

            def map_record(self, mid):
                return MapRecord(mid, 167, 13, 19, 4, (0, 6, 15, 0), True)

        catalog = Catalog()
        edit_native(self.file, 'item', 0, 2, 5, catalog)
        data = self.file.decode(0)
        self.assertEqual(data['bags']['slots'][0][:2], [2, 1])
        self.assertEqual(data['bags']['counts'][0][2], 5)
        edit_native(self.file, 'item', 0, 2, 0, catalog)
        self.assertEqual(self.file.decode(0)['bags']['slots'][0][:2], [0, 1])
        edit_native(self.file, 'position', (1005, 0, 6, 15, 5), catalog)
        meta = self.file.decode(0)['meta']
        self.assertEqual((meta['map'], meta['map_name_id'], meta['direction'], meta['facing']), (1005, 167, 5, 1))
        before = self.file.data
        with self.assertRaises(F.SaveEditError):
            edit_native(self.file, 'item', 0, 3, 1, catalog)
        with self.assertRaises(F.SaveEditError):
            edit_native(self.file, 'position', (1005, 0, 13, 1, 0), catalog)
        self.assertEqual(before, self.file.data)

    def test_recovery_keeps_transition_and_story_state(self):
        base = recovery()
        save = F.NativeSaveFile(F.encode(base))
        edit_native(save, 'gil', 0, 123)
        self.assertEqual(save.decode(0)['map_entry'], base['map_entry'])
        with self.assertRaisesRegex(F.SaveEditError, 'original story state'):
            edit_native(save, 'story', 'flags', 1, 0, 5, 1)
        data = save.decode(0)
        data['meta']['x'] = 17
        before = save.data
        with self.assertRaisesRegex(F.SaveEditError, 'pending transition'):
            save.encode(0, data)
        self.assertEqual(before, save.data)


@unittest.skipUnless(os.environ.get('FFSERAPH_SAVE_DIR'), 'set FFSERAPH_SAVE_DIR to FFSeraph-written saves')
class TestEngineFiles(unittest.TestCase):
    def test_cross_check(self):
        files = sorted(glob.glob(os.path.join(os.environ['FFSERAPH_SAVE_DIR'], '*.ffsave')))
        self.assertTrue(files)
        for p in files:
            with open(p, 'rb') as fh:
                raw = fh.read()
            d = F.decode(raw)
            self.assertEqual(F.encode(d, raw), raw, p)
            dump = p + '.cpp.txt'
            if os.path.exists(dump):
                with open(dump, encoding='utf-8') as fh:
                    self.assertEqual('\n'.join(F.dump_lines(d)) + '\n', fh.read(), p)


if __name__ == '__main__':
    unittest.main()
