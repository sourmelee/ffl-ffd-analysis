import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ffd.android_export.ffsmith_bake import _bake_messages, _bake_use_rules


class TestFfsmithUseBake(unittest.TestCase):
    def test_message_bake_preserves_character_tokens(self):
        slots = ["", "", "Hello <cha0> and <cha10>!", "<cha0>", "", "", "", "", "", "", "", ""]
        blob = bytearray(struct.pack(">H", 1))
        for value in slots:
            data = value.encode("utf-8")
            blob.extend(struct.pack(">H", len(data)) + data + b"\0")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "text").mkdir()
            self.assertEqual(_bake_messages({"msg0.msd": bytes(blob)}, tmp, [0]), 1)
            baked = (Path(tmp) / "text" / "msg0.bin").read_bytes()
            names = (Path(tmp) / "text" / "names0.bin").read_bytes()
        self.assertEqual(baked[:4], b"FMS2")
        self.assertEqual(struct.unpack_from("<III", baked, 4), (1, 0, len(slots[2])))
        self.assertEqual(baked[16:].decode("utf-8"), slots[2])
        self.assertEqual(names[:4], b"FMS2")
        self.assertEqual(struct.unpack_from("<III", names, 4), (1, 0, len(slots[3])))
        self.assertEqual(names[16:].decode("utf-8"), slots[3])

    def test_message_bake_empty_speaker_and_truncated_record(self):
        blob = bytearray(struct.pack(">H", 1))
        for value in ["", "", "Text", "", "", "", "", "", "", "", "", ""]:
            data = value.encode("utf-8")
            blob.extend(struct.pack(">H", len(data)) + data + b"\0")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "text").mkdir()
            _bake_messages({"msg0.msd": bytes(blob)}, tmp, [0])
            self.assertEqual((Path(tmp) / "text" / "names0.bin").read_bytes(),
                             b"FMS2" + struct.pack("<I", 0))
            with self.assertRaisesRegex(ValueError, "unterminated"):
                _bake_messages({"msg0.msd": bytes(blob[:-1])}, tmp, [0])

    @patch("ffd.characters.parser.parse_chara_set_android", return_value=[])
    @patch("ffd.characters.parser.parse_chara_start_learned", return_value=[])
    @patch("ffd.battle.commands.parse_magic_links", return_value=[])
    @patch("ffd.jobs.progression.parse_command_defs", return_value=[])
    @patch("ffd.jobs.progression.parse_ability_defs", return_value=[])
    @patch("ffd.abilities.parser.parse_magic_android")
    @patch("ffd.items.parser.parse_items_android")
    def test_fuse_v2_appends_item_and_spell_prices(
        self, parse_items, parse_magic, *_mocks
    ):
        item = bytearray(54)
        item[1:5] = (1200).to_bytes(4, "big")
        spell = bytearray(54)
        spell[2:6] = (2400).to_bytes(4, "big")
        parse_items.return_value = [{"body": bytes(item)}]
        parse_magic.return_value = [{"body": bytes(spell), "name": "Spell"}]

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            self.assertEqual(_bake_use_rules(b"synthetic", None, tmp), 1)
            baked = (data_dir / "use.bin").read_bytes()

        self.assertEqual(baked[:4], b"FUSE")
        self.assertEqual(struct.unpack_from("<I", baked, 4)[0], 2)
        item_offset = 10
        self.assertEqual(struct.unpack_from("<I", baked, item_offset + 16)[0], 1200)
        magic_offset = item_offset + 20 + 4
        self.assertEqual(struct.unpack_from("<I", baked, magic_offset + 27)[0], 2400)


if __name__ == "__main__":
    unittest.main()
