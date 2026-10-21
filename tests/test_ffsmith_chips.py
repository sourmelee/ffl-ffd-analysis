"""FFSmith bundle: the FFM7 chip block and ``data/capk.bin`` from ``ffsmith_bake``.

The synthetic tier builds a map chunk the way ``FieldClass::LoadMapInfo`` reads it (no game
data), bakes it with ``_write_ffmap`` and reads the file back with the reader below, which
mirrors FFSmith's ``load_ffmap`` (``Engine/src/data/bundle.cpp``).  The block carries what the
chip, draw-order and chara-drawing rules read besides the tiles (``formats/maps.md`` "Chips",
"Draw order", "Drawing a chara"; ``architecture/asset_pipeline.md`` "FFM7")."""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.android_export import ffsmith_bake as FB  # noqa: E402


def map_chunk(W, H, layers, clear=0, spawn_layer=0, header=(0, 0, 0), bgs=(0, 0, 0, 0),
              slots=((3, 1), (-1, 0)), threshold=0):
    """A map chunk (4-byte size prefix + the LoadMapInfo stream).  *layers*: dicts with tiles /
    attr / second / wrap_x / wrap_y flags and their data."""
    b = bytearray()
    b += bytes([0, 0]) + struct.pack(">hhhh", 0, W, H, clear) + struct.pack(">I", 0xff000000)
    b += bytes([7, 8, bgs[0], bgs[2], bgs[1], bgs[3], 9])        # +0xdc5c +0xaec +0xad8 +0xae0 +0xadc +0xae4 +0xad4
    b += bytes([len(layers)])
    for L in layers:
        b += bytes([L.get("tiles", 0), L.get("attr", 0), L.get("second", 0), 0, 0,
                    L.get("wrap_x", 0), L.get("wrap_y", 0)])
    for L in layers:
        if L.get("tiles"):
            b += struct.pack(f"<{W * H}H", *L["tile"])
            if L.get("second"):
                b += bytes(L["second_data"])
            if L.get("attr"):
                b += bytes(L["plane"])
    b += bytes([spawn_layer]) + struct.pack(">hh", 1, 2) + bytes([0])
    for mc, v in slots:
        b += struct.pack(">bB", mc, v)
    b += bytes([0, 0, 0, 0, 0, 0]) + struct.pack(">hh", 0, 0)
    b += bytes([threshold]) + bytes(header) + bytes([0])
    return struct.pack(">I", len(b) + 4) + bytes(b)


def read_chip_block(b: bytes, p: int, w: int, h: int) -> dict:
    """The FFM7 chip block at *p* (asset_pipeline.md "FFM7")."""
    clear, spawn_layer = struct.unpack_from("<hB", b, p)
    p += 3
    header = tuple(b[p:p + 3]); p += 3
    bgs = tuple(b[p:p + 4]); p += 4
    ratio = b[p]; p += 1
    n = b[p]; p += 1
    flags = list(b[p:p + n]); p += n
    planes = {}
    for k, f in enumerate(flags):
        if f & 1 and f & 2:
            planes[k] = list(b[p:p + w * h]); p += w * h
    return {"clear": clear, "spawn_layer": spawn_layer, "header": header, "bgs": bgs,
            "ratio": ratio, "flags": flags, "planes": planes, "end": p}


def skip_to_chip_block(b: bytes) -> tuple:
    """Walk an FFM7 file up to its chip block, as FFSmith's load_ffmap does."""
    assert b[:4] == b"FFM7"
    w, h, nl = struct.unpack_from("<HHH", b, 4)
    p = 4 + 6 + 8 + 4 + 3
    na = b[p]; p += 1 + 7 * na
    p += nl * w * h * 2
    (elen,) = struct.unpack_from("<I", b, p); p += 4 + elen
    has_pass = b[p]; p += 1 + (w * h if has_pass else 0)
    (ne,) = struct.unpack_from("<H", b, p); p += 2
    for _ in range(ne):
        p += 2 + 2 + 2 + 5 + 31 + 7
        (ns,) = struct.unpack_from("<H", b, p); p += 2
        for _ in range(ns):
            (ln,) = struct.unpack_from("<H", b, p); p += 2 + ln
    return w, h, p


class TestChipBlock(unittest.TestCase):
    def test_layers_planes_and_header_bytes(self):
        W, H = 3, 2
        layers = [
            {"tiles": 1, "attr": 1, "wrap_x": 1, "tile": [1, 2, 3, 0x101, 0, 4],
             "plane": [0, 7, 0, 6, 17, 5]},
            {"tiles": 0, "wrap_y": 1},                                   # no tiles: not in FFM
            {"tiles": 1, "second": 1, "tile": [0] * 6, "second_data": [9] * 6},
        ]
        raw = map_chunk(W, H, layers, clear=0x120, spawn_layer=2, header=(1, 0, 1),
                        bgs=(18, 15, 4, 2))
        info = FB._map_info(raw)
        self.assertIsNotNone(info)
        blk = read_chip_block(FB._chip_block(info, W, H), 0, W, H)
        self.assertEqual(blk["clear"], 0x120)
        self.assertEqual(blk["spawn_layer"], 2)
        self.assertEqual(blk["header"], (1, 0, 1))                     # +0xdc30 +0xdc31 +0xdc32
        self.assertEqual(blk["bgs"], (18, 15, 4, 2))                   # +0xad8 +0xadc +0xae0 +0xae4
        self.assertEqual(blk["ratio"], 9)                              # +0xad4
        self.assertEqual(blk["flags"], [1 | 2 | 8, 16, 1 | 4])
        self.assertEqual(blk["planes"], {0: [0, 7, 0, 6, 17, 5]})      # the second plane is not baked

    def test_unparsed_header_says_no_engine_layers(self):
        blk = read_chip_block(FB._chip_block(None, 4, 4), 0, 4, 4)
        self.assertEqual((blk["clear"], blk["flags"], blk["header"]), (0, [], (0, 0, 0)))
        self.assertEqual(blk["end"], 12)

    def test_size_mismatch_says_no_engine_layers(self):
        raw = map_chunk(2, 2, [{"tiles": 1, "tile": [1, 1, 1, 1]}])
        blk = read_chip_block(FB._chip_block(FB._map_info(raw), 3, 2), 0, 3, 2)
        self.assertEqual(blk["flags"], [])

    def test_block_follows_the_events(self):
        W, H = 2, 1
        layers = [{"tiles": 1, "attr": 1, "tile": [5, 6], "plane": [1, 0]}]
        raw = map_chunk(W, H, layers, header=(0, 1, 0))
        parsed = {"w": W, "h": H, "layers": [[(0, 0, 5), (0, 0, 6)]], "_event": b"xy"}
        events = [{"id": 3, "x": 1, "y": 0, "w": 1, "hgt": 1, "type": 0, "boot": 1, "img": 7,
                   "var": 0, "scripts": [b"\x01\x02"]}]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "m.ffmap")
            FB._write_ffmap(path, parsed, None, None, events, FB._map_info(raw))
            with open(path, "rb") as fh:
                b = fh.read()
        w, h, p = skip_to_chip_block(b)
        blk = read_chip_block(b, p, w, h)
        self.assertEqual(blk["end"], len(b))
        self.assertEqual((blk["header"], blk["flags"], blk["planes"]), ((0, 1, 0), [3], {0: [1, 0]}))

    def test_battle_backgrounds_are_baked(self):
        import io
        from PIL import Image
        def png(c):
            bio = io.BytesIO()
            Image.new("RGB", (4, 2), c).save(bio, "PNG")
            return bio.getvalue()
        files = {"btlbg0_0.png": png((1, 2, 3)), "btlbg7_2.png": png((9, 8, 7)), "btlbgX.png": png((0, 0, 0))}
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "ui"))
            baked = FB._bake_ui(files, td)
            self.assertEqual(sorted(baked), ["btlbg.tex", "btlbg0_0.tex", "btlbg7_2.tex"])
            with open(os.path.join(td, "ui", "btlbg7_2.tex"), "rb") as fh:
                b = fh.read()
            self.assertEqual((b[:4], struct.unpack_from("<II", b, 4), b[12:16]), (b"FTEX", (4, 2), bytes([9, 8, 7, 255])))

    def test_capk_is_baked_verbatim(self):
        capk = struct.pack("<II", 1, 8) + struct.pack(">H", 1) + bytes(range(7)) + b"\x00\x40"
        files = {"capk.dat": capk}
        with tempfile.TemporaryDirectory() as td:
            FB.bake(out_dir=td, src_files=_Files(files), limit=0)
            with open(os.path.join(td, "data", "capk.bin"), "rb") as fh:
                self.assertEqual(fh.read(), capk)


class _Files(dict):
    """A name → bytes mapping with ``get`` (what ``bake(src_files=…)`` takes)."""


if __name__ == "__main__":
    unittest.main()
