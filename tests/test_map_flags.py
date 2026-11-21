"""Synthetic original-ARM field owner vectors, with no retail content."""
from pathlib import Path
import unittest
from ffd.field.map_flags import set_map_camera_flags


class TestMapCameraFlags(unittest.TestCase):
    def test_original_arm_projection(self):
        rows = (Path(__file__).parent / 'fixtures/field_map_camera_arm.txt').read_text().splitlines()
        self.assertEqual(rows[0], 'SERAPH_MAP_CAMERA_ARM_V1')
        self.assertEqual(len(rows) - 1, 256)
        for i, row in enumerate(rows[1:]):
            selectors, values, flags, mirrors, ef, eo, ec, es, em, ex = map(int, row.split())
            state = dict(flags=flags, overhead=2 if mirrors else 0, camera_clamp=bool(mirrors & 1),
                         save_menu=bool(mirrors & 2), minimap=bool(mirrors & 4), camera_option=bool(mirrors & 8),
                         untouched=123)
            before = dict(state)
            expected = dict(flags=ef, overhead=eo, camera_clamp=bool(ec), save_menu=bool(es),
                            minimap=bool(em), camera_option=bool(ex), untouched=123)
            with self.subTest(profile=i):
                self.assertEqual(set_map_camera_flags(state, selectors, values), expected)
                self.assertEqual(state, before)

    def test_coverage_error_preserves_input(self):
        state = dict(flags=0x100, camera_clamp=True)
        with self.assertRaisesRegex(ValueError, 'outside this model'):
            set_map_camera_flags(state, 0x22, 0)
        self.assertEqual(state, dict(flags=0x100, camera_clamp=True))
