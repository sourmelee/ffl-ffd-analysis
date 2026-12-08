"""Layout-preserving OBB repack (synthetic containers shaped like the retail OBB)."""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.containers.obb import _xor14_inplace, dict_to_obb, load_obb_as_dict, repack_obb  # noqa: E402

TRAILER = bytes(range(16))      # stands in for the retail 16-byte trailer


def retail_shaped(chunks):
    """Build an OBB like retail: FAT chunk, then chunks of several files, each chunk
    starting with b'FFDL' and ending with 4 zero bytes; header word = end of chunks;
    16 trailing bytes after the last chunk. ``chunks`` is a list of [(name, payload)]."""
    files = [(name, data) for chunk in chunks for name, data in chunk]
    names = bytearray()
    name_offsets = []
    for name, _ in files:
        name_offsets.append(len(names))
        encoded = name.encode()
        names += bytes([len(encoded)]) + encoded + b"\0"
    num_chunks = len(chunks) + 1
    fat_start = 12 + 4 * (num_chunks + 1)
    info_size = 20 + 24 * len(files)
    fat = bytearray(b"FFDL" + struct.pack("<IIII", 0x10, info_size, info_size + len(names), len(files)))
    fat += bytes(24 * len(files)) + names + bytes((-len(names)) % 4 + 4)
    offsets = [fat_start]
    body = bytearray()
    records = []
    position = fat_start + len(fat)
    for chunk_id, chunk in enumerate(chunks, 1):
        offsets.append(position + len(body))
        piece = bytearray(b"FFDL")
        for name, data in chunk:
            records.append((chunk_id, len(piece), len(data)))
            piece += data
        piece += bytes(4)
        body += piece
    offsets.append(position + len(body))
    for i, (chunk_id, d_offset, size) in enumerate(records):
        struct.pack_into("<IIIIII", fat, 20 + 24 * i, name_offsets[i], size, size, chunk_id, d_offset, 0)
    header = bytearray(b"FFDL" + struct.pack("<II", offsets[-1], num_chunks))
    header += b"".join(struct.pack("<I", value) for value in offsets)
    out = header + fat + body + TRAILER
    _xor14_inplace(out, 4)
    return bytes(out)


CHUNKS = [[("a.dat", b"alpha" * 3), ("b.dat", b"bravo"), ("c.dat", b"charlie!")],
          [("d.dat", b"delta" * 10)],
          [("e.dat", b"echo"), ("f.dat", b"foxtrot")]]


class RepackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.original = os.path.join(self.temp.name, "main.obb")
        with open(self.original, "wb") as fh:
            fh.write(retail_shaped(CHUNKS))
        self.out = os.path.join(self.temp.name, "out.obb")

    def read(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def test_noop_repack_is_byte_identical(self):
        report = repack_obb(self.original, {}, self.out)
        self.assertEqual(self.read(self.out), self.read(self.original))
        self.assertEqual((report["changed"], report["size_delta"]), ([], 0))
        same = {"b.dat": b"bravo"}
        self.assertEqual(repack_obb(self.original, same, self.out)["changed"], [])
        self.assertEqual(self.read(self.out), self.read(self.original))

    def test_same_size_replacement_changes_only_payload_bytes(self):
        repack_obb(self.original, {"b.dat": b"BRAVO"}, self.out)
        before, after = self.read(self.original), self.read(self.out)
        self.assertEqual(len(before), len(after))
        self.assertEqual(sum(x != y for x, y in zip(before, after)), 5)
        payloads = load_obb_as_dict(self.out, mode="raw")
        self.assertEqual(payloads["b.dat"], b"BRAVO")

    def test_size_change_shifts_chunks_and_keeps_layout_bytes(self):
        report = repack_obb(self.original, {"b.dat": b"bravo-longer", "e.dat": b""}, self.out)
        self.assertEqual(report["changed"], ["b.dat", "e.dat"])
        self.assertEqual(report["size_delta"], 7 - 4)
        payloads = load_obb_as_dict(self.out, mode="raw")
        expected = {name: data for chunk in CHUNKS for name, data in chunk}
        expected.update({"b.dat": b"bravo-longer", "e.dat": b""})
        self.assertEqual(dict(payloads), expected)
        self.assertEqual(list(payloads), [name for chunk in CHUNKS for name, _ in chunk])
        data = bytearray(self.read(self.out))
        _xor14_inplace(data, 4)
        num_chunks = struct.unpack_from("<I", data, 8)[0]
        offsets = [struct.unpack_from("<I", data, 12 + 4 * i)[0] for i in range(num_chunks + 1)]
        self.assertEqual(struct.unpack_from("<I", data, 4)[0], offsets[-1])
        for start, end in zip(offsets[1:-1], offsets[2:]):
            self.assertEqual(bytes(data[start:start + 4]), b"FFDL")
            self.assertEqual(bytes(data[end - 4:end]), bytes(4))
        self.assertEqual(self.read(self.out)[-16:], self.read(self.original)[-16:])
        self.assertEqual(self.read(self.out)[:4], self.read(self.original)[:4])

    def test_unknown_names_are_refused(self):
        with self.assertRaisesRegex(ValueError, "not in the original"):
            repack_obb(self.original, {"zulu.dat": b"x"}, self.out)
        self.assertFalse(os.path.exists(self.out))

    def test_dict_to_obb_output_is_also_supported(self):
        simple = os.path.join(self.temp.name, "simple.obb")
        dict_to_obb({"x.dat": b"one", "y.dat": b"two"}, simple)
        repack_obb(simple, {}, self.out)
        self.assertEqual(self.read(self.out), self.read(simple))


if __name__ == "__main__":
    unittest.main()
