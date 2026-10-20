"""Synthetic map identity, reordered cells, manual evidence and ambiguity tests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from ffd.tileset_genealogy.fingerprints import add_sheet
from ffd.tileset_genealogy.inventory import mapping_evidence
from ffd.tileset_genealogy.map_context import build_map_context_report, layout_signature
from ffd.tileset_genealogy.map_context_sources import ContextMap
from ffd.tileset_genealogy.model import Corpus, Sheet
from ffd.tileset_genealogy.reporting import json_text, markdown_summary
from ffd.tileset_genealogy.map_context_reporting import write_map_reviews
from tests.test_tileset_genealogy import sheet, tile


def fixture(redraw=False):
    c = Corpus()
    count = 5 if redraw else 4
    source = sheet(c, "A", [tile(i) for i in range(1,count+1)])
    image = Image.new("RGBA", (count*32,32))
    original = [tile(i) for i in range(1,count+1)]
    target = [tile(99) if redraw else original[-1]] + original[:count-1]
    for i, im in enumerate(target):
        image.paste(im.resize((32,32),Image.Resampling.NEAREST),(i*32,0))
    android = Sheet("android/mc/17/variant/0","android","fixture",image.width,32,32,32,mc_id=17,variant=0)
    add_sheet(c,android,image,keep_image=True)
    row = [0,1,4,2,3] if redraw else [0,1,2,3]
    a = ContextMap("mobile/A/mpk/0/map/7","mobile",count,4,[row*4],
                   {0:{"entry":0,"palette":0}},chapter="A",map_id=7,raw_sha256="mobilehash",
                   animation_known_slots={0})
    b = ContextMap("android/mpkh/2/pack/0/map/99","android",count,4,
                   [[(word+1)%count for word in row]*4], {0:{"mc_id":17,"variant":0}},
                   group=2,map_id=99,raw_sha256="androidhash",animation_known_slots={0})
    c.map_data={a.id:a,b.id:b}
    return c,a,b,source


def confirmed(a,b,**kwargs):
    return {"pairs":[{"mobile":a.id,"android":b.id,"confirmed":True,
                       "evidence":"Synthetic human confirmation",**kwargs}]}


class TestConservativeMapPairing(unittest.TestCase):
    def test_reordered_cells_are_not_position_identity(self):
        c,a,b,_=fixture()
        self.assertEqual(layout_signature(a),layout_signature(b))
        r=build_map_context_report(c)
        self.assertEqual(r["summary"]["unique_strong_content_pairs"],1)
        self.assertEqual(r["summary"]["coordinate_cell_edges"],4)
        self.assertEqual(r["summary"]["reordered_coordinate_edges"],4)
        self.assertTrue(all(e["source"].rsplit("/",1)[-1] != e["destination"].rsplit("/",1)[-1]
                            for e in r["map_context_evidence"]))

    def test_map_context_can_support_a_redraw_without_fuzzy_matching(self):
        c,a,b,_=fixture(redraw=True)
        r=build_map_context_report(c)
        self.assertEqual(r["summary"]["unique_strong_content_pairs"],1)
        edge=next(e for e in r["map_context_evidence"] if e["source"].endswith("/cell/4"))
        self.assertEqual(edge["visual_or_manual_witness"],"NO_STATIC_VISUAL_MATCH")
        self.assertEqual(edge["confidence"],"MEDIUM")
        self.assertEqual(edge["independent_witness_tiles"],4)
        self.assertGreater(edge["neighbourhood_supported_positions"],0)
        self.assertFalse(edge["historical_identity_established"])

    def test_own_drawing_is_not_its_independent_context(self):
        c,_,_,_=fixture()
        r=build_map_context_report(c)
        self.assertTrue(all(e["independent_witness_tiles"]==3 for e in r["map_context_evidence"]))
        self.assertTrue(all(e["confidence"]=="LOW" for e in r["map_context_evidence"]))

    def test_numeric_id_does_not_break_a_content_tie(self):
        c,a,b,_=fixture()
        other=copy.deepcopy(b); other.id="android/mpkh/9/pack/0/map/7";other.map_id=7;other.group=9
        c.map_data[other.id]=other
        r=build_map_context_report(c)
        self.assertEqual(r["summary"]["ambiguous_map_candidates"],2)
        self.assertFalse(r["map_pairs"])
        self.assertFalse(r["map_context_evidence"])

    def test_dimensions_and_numeric_id_alone_do_not_pair_maps(self):
        c,a,b,_=fixture()
        b.map_id=a.map_id
        b.layers=[[0]*16]
        r=build_map_context_report(c)
        self.assertFalse(r["map_pairs"])

    def test_generic_repeated_grass_is_not_distinct_evidence(self):
        c,a,b,_=fixture()
        a.layers=[[0]*16];b.layers=[[1]*16]
        r=build_map_context_report(c)
        self.assertFalse(r["map_pairs"])
        self.assertEqual(r["map_pair_candidates"][0]["metrics"]["independent_content_tiles"],1)

    def test_unknown_animation_cannot_anchor(self):
        c,a,b,_=fixture()
        a.animation_known_slots=set()
        self.assertFalse(build_map_context_report(c)["map_pairs"])

    def test_animated_cells_cannot_anchor(self):
        c,a,b,_=fixture()
        a.animated={(0,i) for i in range(4)}
        self.assertFalse(build_map_context_report(c)["map_pairs"])

    def test_absent_cell_references_prevent_auto_promotion(self):
        c,a,b,_=fixture(redraw=True)
        a.slots={}
        r=build_map_context_report(c)
        self.assertFalse(r["map_pairs"])
        self.assertGreater(r["map_pair_candidates"][0]["metrics"]["unresolved_cell_positions"],0)

    def test_absent_layers_are_not_reindexed_implicitly(self):
        c,a,b,_=fixture()
        b.layers=[None,b.layers[0]]
        self.assertFalse(build_map_context_report(c)["map_pairs"])
        r=build_map_context_report(c,confirmed(a,b,layers=[[0,1]]))
        self.assertEqual(len(r["map_pairs"]),1)
        self.assertTrue(all(s["android_layer"]==1 for e in r["map_context_evidence"] for s in e["coordinate_samples"]))

    def test_manual_confirmation_supports_redrawn_map(self):
        c,a,b,_=fixture()
        a.animation_known_slots=set()
        r=build_map_context_report(c,confirmed(a,b))
        self.assertEqual(r["summary"]["explicitly_confirmed_pairs"],1)
        self.assertEqual(len(r["map_context_evidence"]),4)
        self.assertTrue(all(e["confidence"]=="HIGH" for e in r["map_context_evidence"]))
        self.assertTrue(all(e["animated_or_unverified_base_cell"] for e in r["map_context_evidence"]))

    def test_unconfirmed_manifest_is_not_confirmation(self):
        c,a,b,_=fixture()
        r=build_map_context_report(c,{"pairs":[{"mobile":a.id,"android":b.id,"confirmed":False}]})
        self.assertFalse(r["map_pairs"])

    def test_stale_hash_and_missing_evidence_are_rejected(self):
        c,a,b,_=fixture()
        with self.assertRaises(ValueError):build_map_context_report(c,confirmed(a,b,mobile_sha256="wrong"))
        with self.assertRaises(ValueError):build_map_context_report(c,confirmed(a,b,evidence=""))

    def test_non_one_to_one_layer_alignment_is_rejected(self):
        c,a,b,_=fixture()
        for alignment in (2, [[0,0],[0,0]], [[0,5]], [[-1,0]], [["0",0]]):
            with self.subTest(alignment=alignment),self.assertRaises(ValueError):
                build_map_context_report(c,confirmed(a,b,layers=alignment))

    def test_explicit_dimensions_must_match(self):
        c,a,b,_=fixture()
        b.width=8
        with self.assertRaises(ValueError):build_map_context_report(c,confirmed(a,b))

    def test_one_to_many_cells_remain_ambiguous(self):
        c,a,b,_=fixture()
        a.layers=[[0]*16];b.layers=[[0,1]*8]
        r=build_map_context_report(c,confirmed(a,b))
        self.assertEqual(r["summary"]["ambiguous_cell_edges"],2)
        self.assertTrue(all(e["requires_review"] for e in r["map_context_evidence"]))

    def test_coordinate_samples_are_bounded_and_digest_reproducible(self):
        c,a,b,_=fixture()
        a.layers=[[0]*16];b.layers=[[1]*16]
        r=build_map_context_report(c,confirmed(a,b))
        edge=r["map_context_evidence"][0]
        self.assertEqual(edge["coordinate_count"],16)
        self.assertEqual(len(edge["coordinate_samples"]),8)
        self.assertEqual(edge["coordinate_sha256"],build_map_context_report(c,confirmed(a,b))["map_context_evidence"][0]["coordinate_sha256"])


class TestManualEvidenceAndReview(unittest.TestCase):
    def test_manual_family_conflict_is_retained_without_promotion(self):
        c,a,b,s=fixture()
        s.metadata["android_mapping"]=mapping_evidence("A",0,0,{}, {"entries":{"A":{"0":{"mc_id":99}}}})
        self.assertFalse(build_map_context_report(c)["map_pairs"])
        r=build_map_context_report(c,confirmed(a,b))
        self.assertEqual(len(r["disagreements"]),4)
        self.assertTrue(all(e["confidence"]=="LOW" for e in r["map_context_evidence"]))
        self.assertEqual(s.metadata["android_mapping"]["mc_id"],99)

    def test_cell_remap_and_flip_are_evidence_not_converter_changes(self):
        c,a,b,s=fixture()
        s.metadata["android_mapping"]=mapping_evidence("A",0,0,{}, {"entries":{"A":{"0":{"mc_id":17}}}})
        record={"mobile_col":0,"mobile_row":0,"flip_h":True}
        c.manual_evidence={"custom_palettes.json":{"builds":{"A":{"0":{"0":{"cell_map":{"1,0":record}}}}}}}
        before=copy.deepcopy(c.manual_evidence)
        r=build_map_context_report(c)
        self.assertEqual(r["map_pairs"][0]["metrics"]["witness_types"]["manual_cell_remap"],4)
        self.assertEqual(c.manual_evidence,before)

    def test_explicit_mapping_alias_scopes_build_without_changing_identity(self):
        c,a,b,s=fixture()
        s.metadata["android_mapping"]=mapping_evidence("A",0,0,{},
            {"entries":{"ConfirmedSlot":{"0":{"mc_id":17}}}},slot="ConfirmedSlot")
        c.manual_evidence={"custom_palettes.json":{"builds":{"ConfirmedSlot":{"0":{"0":{
            "cell_map":{"1,0":{"mobile_col":0,"mobile_row":0}}}}}}}}
        r=build_map_context_report(c)
        self.assertEqual(r["map_pairs"][0]["metrics"]["witness_types"]["manual_cell_remap"],4)
        self.assertIn("/A/",r["map_pairs"][0]["mobile"])

    def test_force_android_cell_does_not_become_manual_mobile_anchor(self):
        c,a,b,s=fixture()
        s.metadata["android_mapping"]=mapping_evidence("A",0,0,{}, {"entries":{"A":{"0":{"mc_id":17}}}})
        c.manual_evidence={"custom_palettes.json":{"builds":{"A":{"0":{"0":{"force_android_cells":["0,0"]}}}}}}
        self.assertFalse(build_map_context_report(c)["map_pairs"])
        r=build_map_context_report(c,confirmed(a,b))
        self.assertTrue(any(e["manual_evidence"]["force_android_cell"] for e in r["map_context_evidence"]))

    def test_report_order_and_original_corpus_are_stable(self):
        c,a,b,_=fixture(redraw=True)
        before=copy.deepcopy((a.layers,b.layers,c.manual_evidence))
        first=json_text(build_map_context_report(c))
        c.map_data=dict(reversed(list(c.map_data.items())));c.tiles.reverse();c.sheets.reverse()
        self.assertEqual(first,json_text(build_map_context_report(c)))
        self.assertEqual(before,(a.layers,b.layers,c.manual_evidence))

    def test_headless_review_has_no_fabricated_confirmations(self):
        c,a,b,_=fixture(redraw=True)
        r=build_map_context_report(c)
        self.assertIn("Numeric map IDs",markdown_summary(r))
        with tempfile.TemporaryDirectory() as td:
            artifacts=write_map_reviews(r,c,Path(td),1)
            self.assertEqual(len(artifacts),1)
            proposals=json.loads((Path(td)/"map-pair-review-proposals.json").read_text())
            self.assertTrue(all(p["confirmed"] is False for p in proposals["pairs"]))
            self.assertEqual(proposals["pairs"][0]["mobile_sha256"],a.raw_sha256)

    def test_tied_maps_have_review_pages_without_coordinate_edges(self):
        c,a,b,_=fixture()
        other=copy.deepcopy(b);other.id="android/mpkh/9/pack/0/map/7"
        c.map_data[other.id]=other
        r=build_map_context_report(c)
        self.assertFalse(r["map_context_evidence"])
        with tempfile.TemporaryDirectory() as td:
            artifacts=write_map_reviews(r,c,Path(td),1)
            self.assertEqual(len(artifacts),1)
            self.assertEqual(artifacts[0]["kind"],"unconfirmed_map_pair_review")
            self.assertEqual(artifacts[0]["status"],"AMBIGUOUS_CONTENT_CANDIDATE")


if __name__=="__main__":unittest.main()
