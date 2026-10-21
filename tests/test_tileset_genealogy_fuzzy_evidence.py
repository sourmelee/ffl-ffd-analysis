"""Retail-free checks that fuzzy context preserves human correspondence evidence."""
import copy
import json
import unittest

from PIL import Image

from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.fuzzy_evidence import Evidence, manual_seeds
from ffd.tileset_genealogy.model import Corpus, Sheet
from tests.test_tileset_genealogy import sheet, tile


def binding(mc=17, variant=0, manual=True, **extra):
    return {"mc_id": mc, "variant": variant, "manual_confirmed": manual,
            "source": "override_palette" if manual else "statistical", **extra}


def android(corpus, mc=17, variant=0, count=3):
    image = Image.new("RGBA", (count * 32, 32))
    for i in range(count):
        image.paste(tile(i + 20, 32), (i * 32, 0))
    s = Sheet(f"android/mc/{mc}/variant/{variant}", "android", "synthetic",
              image.width, image.height, 32, 32, mc_id=mc, variant=variant)
    add_sheet(corpus, s, image)
    return s


def members(corpus, s, *cells):
    return [t for t in corpus.tiles if t.sheet_id == s.id and (not cells or t.cell in cells)]


def saved(corpus, record=None, chapter="A", variant=0, force=None):
    corpus.manual_evidence = {"custom_palettes.json": {"builds": {
        chapter: {"0": {str(variant): {"cell_map": {"0,0": record} if record is not None else {},
                                      "force_android_cells": force or []}}}}}}


class TestFuzzyEvidence(unittest.TestCase):
    def test_confirmed_mobile_families_conflict_without_losing_evidence(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding(17))
        b = sheet(c, "B", [tile(2)], mapping=binding(18))
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertTrue(result["manual_conflict"])
        self.assertEqual(result["manual_family_conflicts"][0]["source_manual_mc_id"], 17)
        self.assertEqual(result["manual_family_conflicts"][0]["destination_manual_mc_id"], 18)
        self.assertFalse(result["support_types"])

    def test_same_manual_family_is_context_not_a_cell_identity_decision(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = sheet(c, "B", [tile(2)], mapping=binding())
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["support_types"], ["manual_override"])
        self.assertNotIn("cell_identity", result)
        self.assertEqual(result["shared_exact_drawing_support"], 0)

    def test_statistical_context_is_weaker_and_numeric_ids_are_not_context(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = sheet(c, "B", [tile(2)], mapping=binding(manual=False))
        evidence = Evidence(c)
        self.assertEqual(evidence.assess(members(c, a), members(c, b))["support_types"],
                         ["existing_statistical_match"])
        b.metadata["android_mapping"] = binding(manual=False, source="numeric_fallback")
        self.assertFalse(Evidence(c).assess(members(c, a), members(c, b))["support_types"])

    def test_android_manual_family_and_variant_conflicts_remain_separate(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c, variant=1)
        d = android(c, mc=18)
        result = Evidence(c).assess(members(c, a), members(c, b) + members(c, d))
        self.assertTrue(result["manual_conflict"])
        self.assertEqual({item["kind"] for item in result["manual_family_conflicts"]},
                         {"manual_family_conflict", "manual_variant_disagreement"})
        self.assertEqual(result["source_platform"], "mobile")
        self.assertEqual(result["destination_platform"], "android")

    def test_shared_exact_drawings_are_distinct_per_cross_chapter_pair(self):
        c = Corpus()
        drawings = [tile(i) for i in range(1, 5)] + [tile(1)] * 20
        a = sheet(c, "A", drawings)
        b = sheet(c, "B", drawings)
        d = sheet(c, "B", drawings, palette=1)
        result = Evidence(c).assess(members(c, a), members(c, b) + members(c, d))
        self.assertEqual(result["shared_exact_drawing_support"], 4)
        self.assertEqual(result["support_types"], ["sheet_subset"])
        same_chapter = Evidence(c).assess(members(c, b), members(c, d))
        self.assertEqual(same_chapter["shared_exact_drawing_support"], 0)

    def test_repeated_grass_and_flat_blank_do_not_become_sheet_support(self):
        c = Corpus()
        drawings = [tile(1)] * 40 + [Image.new("RGBA", (16, 16))] * 20
        a = sheet(c, "A", drawings)
        b = sheet(c, "B", drawings)
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["shared_exact_drawing_support"], 1)
        self.assertFalse(result["support_types"])

    def test_remap_agreement_uses_any_source_cell_in_group_and_preserves_raw(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1), tile(2)], mapping=binding())
        b = android(c)
        raw = {"mobile_col": 1, "mobile_row": 0, "flip_h": False, "note": "keep me"}
        saved(c, raw)
        before = copy.deepcopy(c.manual_evidence)
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["saved_remaps"][0]["status"], "agrees_with_source_occurrence")
        self.assertIn("manual_cell_remap", result["support_types"])
        result["saved_remaps"][0]["record"]["note"] = "changed returned copy"
        self.assertEqual(c.manual_evidence, before)

    def test_local_remap_disagreement_is_a_manual_conflict(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1), tile(2)], mapping=binding())
        b = android(c)
        saved(c, {"mobile_col": 1, "mobile_row": 0})
        result = Evidence(c).assess(members(c, a, 0), members(c, b))
        self.assertTrue(result["manual_conflict"])
        self.assertEqual(result["saved_remaps"][0]["status"], "disagrees")

    def test_malformed_local_coordinate_is_retained_without_coercion(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c)
        raw = {"mobile_col": [0], "mobile_row": "0"}
        saved(c, raw)
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["saved_remaps"][0]["record"], raw)
        self.assertEqual(result["saved_remaps"][0]["status"], "disagrees")
        self.assertEqual(manual_seeds(c)[0]["status"], "UNAVAILABLE_SOURCE")

    def test_remote_remap_is_not_reinterpreted(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c)
        raw = {"mobile_col": 99, "mobile_row": 0, "src_chapter": "elsewhere",
               "src_cpk": 7, "src_palette": 4}
        saved(c, raw)
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertFalse(result["manual_conflict"])
        self.assertEqual(result["saved_remaps"][0]["status"], "remote_source_not_reinterpreted")
        self.assertNotIn("manual_cell_remap", result["support_types"])
        self.assertEqual(manual_seeds(c)[0]["status"], "UNASSESSED_REMOTE_SOURCE")
        self.assertFalse(manual_seeds(c)[0]["source_occurrences"])

    def test_flip_is_retained_without_becoming_an_untransformed_pixel_witness(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0, "flip_h": True})
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertTrue(result["saved_remaps"][0]["record"]["flip_h"])
        self.assertFalse(result["saved_remaps"][0]["pixel_transform_assessed"])
        self.assertNotIn("manual_cell_remap", result["support_types"])
        self.assertEqual(manual_seeds(c)[0]["status"], "UNASSESSED_FLIP")

    def test_force_android_cells_cannot_become_native_remap_witnesses(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0}, force=["0,0", "1,0"])
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["force_android_cells"], [t.id for t in members(c, b, 0, 1)])
        self.assertNotIn("manual_cell_remap", result["support_types"])
        self.assertEqual({seed["status"] for seed in manual_seeds(c)}, {"FORCE_ANDROID"})

    def test_build_scopes_require_exact_chapter_entry_variant_and_mc_binding(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0}, chapter="B")
        self.assertFalse(Evidence(c).assess(members(c, a), members(c, b))["saved_remaps"])
        saved(c, {"mobile_col": 0, "mobile_row": 0}, variant=1)
        self.assertFalse(Evidence(c).assess(members(c, a), members(c, b))["saved_remaps"])
        saved(c, {"mobile_col": 0, "mobile_row": 0})
        a.metadata["android_mapping"] = binding(mc=18)
        self.assertFalse(Evidence(c).assess(members(c, a), members(c, b))["saved_remaps"])
        a.metadata["android_mapping"] = binding(manual=False, source="numeric_fallback")
        self.assertFalse(Evidence(c).assess(members(c, a), members(c, b))["saved_remaps"])
        self.assertFalse(manual_seeds(c))

    def test_already_resolved_mapping_alias_can_scope_a_build(self):
        c = Corpus()
        a = sheet(c, "source_filename", [tile(1)], mapping=binding(lookup_chapter="Chapter 1"))
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0}, chapter="Chapter1")
        result = Evidence(c).assess(members(c, a), members(c, b))
        self.assertEqual(result["saved_remaps"][0]["status"], "agrees_with_source_occurrence")

    def test_manual_seeds_respect_source_palette_variant_binding(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1)], mapping=binding())
        sheet(c, "A", [tile(2)], palette=1, mapping=binding(variant=1))
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0})
        seeds = manual_seeds(c)
        self.assertEqual(len(seeds), 1)
        self.assertEqual(seeds[0]["source_occurrences"], [members(c, a)[0].id])
        self.assertEqual(seeds[0]["destination_occurrence"], members(c, b)[0].id)
        self.assertEqual(seeds[0]["status"], "ASSESSABLE")

    def test_group_order_is_deterministic_and_pair_support_is_cached(self):
        c = Corpus()
        a = sheet(c, "A", [tile(1), tile(2)], mapping=binding())
        b = android(c)
        saved(c, {"mobile_col": 0, "mobile_row": 0})
        evidence = Evidence(c)
        left, right = members(c, a), members(c, b)
        first = evidence.assess(left, right)
        second = evidence.assess(list(reversed(left)), list(reversed(right)))
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(len(evidence._pairs), 1)
        self.assertEqual(len(evidence._builds), 1)


if __name__ == "__main__":
    unittest.main()
