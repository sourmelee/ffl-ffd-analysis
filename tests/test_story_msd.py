"""Story dialogue banks and system_message section 1 (synthetic fixtures only)."""
from __future__ import annotations

import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.text.parser import STORY_SLOTS, parse_msd, parse_story_msd  # noqa: E402
from ffd.text.system_message import (SYSTEM_MESSAGE_SECTIONS, parse_system_message_msd,  # noqa: E402
                                     parse_system_message_section)


def _slot(text):
    data = text.encode("utf-8")
    return struct.pack(">H", len(data)) + data + b"\0"


def story(records, trailing=b""):
    return struct.pack(">H", len(records)) + b"".join(
        _slot(text) for record in records for text in record) + trailing


def record(english, speaker=""):
    slots = [f"slot{i}" for i in range(STORY_SLOTS)]
    slots[2:4] = [english, speaker]
    return slots


class StoryMsdTests(unittest.TestCase):
    def test_strict_parse_with_long_strings_and_trailing_bytes(self):
        long_text = "é" * 200              # 400 bytes: needs the u16 length
        data = story([record("Hello", "Hero"), record(long_text)], trailing=b"tail")
        records = parse_story_msd(data)
        self.assertEqual([r[2] for r in records], ["Hello", long_text])
        self.assertEqual(records[0][3], "Hero")
        self.assertEqual(parse_msd(data), [["Hello", long_text]])

    def test_malformed_story_data_is_rejected(self):
        data = story([record("Hello")])
        for broken in (b"", b"\x00", data[:-3], data.replace(b"Hello\x00", b"Hello\x01")):
            with self.assertRaises(ValueError):
                parse_story_msd(broken)

    def test_non_story_files_keep_previous_behaviour(self):
        flat = bytes([5]) + b"Fire!" + bytes([4]) + b"Bolt"
        self.assertEqual(parse_msd(flat), [["Fire!", "Bolt"]])
        self.assertEqual(parse_msd(b""), [])


class SystemTextSectionTests(unittest.TestCase):
    def test_section_1_is_system_text(self):
        self.assertEqual(SYSTEM_MESSAGE_SECTIONS[1], ("SystemText", 6, False))
        languages = ["なし", "None", "Aucun", "无", "無", "없음"]
        section = struct.pack(">H", 1) + b"".join(_slot(t) for t in languages)
        header_size = 4 * 3
        toc = struct.pack("<3I", 2, header_size, header_size + len(section))
        data = toc + section
        self.assertEqual(parse_system_message_section(data, 1), [languages])
        parsed = parse_system_message_msd(data)
        self.assertEqual(parsed["SystemText"][0]["en"], "None")


if __name__ == "__main__":
    unittest.main()
