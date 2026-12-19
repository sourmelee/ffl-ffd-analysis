"""Synthetic map excerpts and Android chip playback for the tileset review queue."""

import struct
import unittest

from ffd.maps.tileset_review_queue import ChipAnimations, excerpt_draws, indexed_maps, select_excerpts
from ffd.tileset_genealogy.map_context_sources import ContextMap
from tools.tileset_review_queue import html


def animation_source(*, speed=4):
    # Three chip records, with chip 1 looping and chip 2 ping-ponging.
    loop = (1 << 8) | (3 << 11)
    ping_pong = (1 << 8) | (1 << 9) | (3 << 11)
    section = struct.pack(">H", 3)
    section += b"".join(struct.pack(">I", flags) + bytes(3) for flags in (0, loop, ping_pong))
    blob = bytes(4) + struct.pack("<I", 8) + section + bytes(2)
    return ChipAnimations(blob, bytes(0x91) + bytes([speed]))


class TilesetReviewQueueTests(unittest.TestCase):
    def test_native_ticks_and_ping_pong(self):
        source = animation_source()
        self.assertEqual(source.sequence(0, 0), (0, (0,)))
        self.assertEqual(source.sequence(0, 1), (4, (1, 2, 3)))
        self.assertEqual(source.sequence(0, 2), (4, (2, 3, 4, 3)))
        disabled = animation_source(speed=0)
        self.assertEqual(disabled.sequence(0, 2), (0, (2,)))
        self.assertTrue(disabled.unavailable(0, [2]))

    def test_detects_fallback_at_later_frame(self):
        record = ContextMap("map1", "android", 3, 1, [[0, 1, 2]], {0: {"mc_id": 0, "variant": 1}})
        empty = ContextMap("map2", "android", 2, 1, [[0, 0]], {0: {"mc_id": 0, "variant": 1}})
        index = indexed_maps([record, empty])
        selected, usage = select_excerpts(index["mc0_1"], "mc0_1", {4}, set(), animation_source())
        self.assertEqual(usage, {"bound": 2, "used": 1, "fallback": 1, "animated": 1, "animation_unknown": 0})
        self.assertEqual(selected, [[record, (0, 0, 3, 1), ["placements", "Android art", "animation"]]])

    def test_preserves_planes_and_routes_original_variant_fallback(self):
        slots = {0: {"mc_id": 0, "variant": 1}, 1: {"mc_id": 1, "variant": 2}}
        record = ContextMap("map1", "android", 2, 1, [[0, 1], None, [256, 258]], slots)
        atlases = {"mc0_1": "target", "mc1_0": "neighbor"}
        draws = excerpt_draws(record, (0, 0, 2, 1), "mc0_1", animation_source(), atlases.get)
        self.assertEqual(draws, [[1, "target", True, 4, [1, 2, 3]], [0, "neighbor", False, 0, [0]],
                                 [1, "neighbor", False, 0, [2]]])

    def test_html_safe_embedded_data(self):
        markup = html({"rows": [{"note": "</script><h1>unsafe</h1>"}]})
        self.assertNotIn("</script><h1>unsafe", markup)
        self.assertIn(r"\u003c/script>", markup)
        self.assertIn("Approve for promotion", markup)


if __name__ == "__main__":
    unittest.main()
