from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ffd.maps.reconstruction_review import combine_reports,read_reports,validate_sources,validate_snapshots,open_combined_review
from ffd.maps.linking import MapCatalogue
from tests import test_map_linking as maps
from tests import test_seam_checker as seam_fixtures


def report(layout="one",mobile="MobileA",android="AndroidA",pixel="donor"):
    return {"schema":"fforacle-seam-review-v1","crop_fingerprint":"rgba-transparent-rgb-zero-v1",
        "mobile":mobile,"android":android,"mobile_sha256":mobile,"android_sha256":android,
        "mobile_layer":0,"android_layer":0,"dimensions":[4,3],"layout_signature":layout,
        "correspondences":[{"target":[17,0],"target_cell":[6,15],"source":{"chapter":"Chapter1","cpk_entry":17,"palette":0},
            "source_cell":[7,7],"status":"port gap","conflict":False,"animated":False,"animation_unknown":False,
            "positions":[[1,1]],"crop_visible":{"mobile":True,"android":True,"port":False},
            "crop_sha256":{"mobile":pixel,"android":"reference","port":"empty"},
            "provenance":{"history":[],"warnings":[]}}]}


class CombinationTests(unittest.TestCase):
    def combine(self,*reports):return combine_reports(reports)['destinations'][0]

    def test_repeated_exports_and_chapter_dumps_do_not_add_distinct_layouts(self):
        a=report();b=report(mobile="AnotherChapter")
        result=combine_reports([a,deepcopy(a),b])
        self.assertEqual(result['duplicate_exports_ignored'],1)
        self.assertEqual(result['destinations'][0]['donors'][0]['distinct_layouts'],1)
        self.assertEqual(result['destinations'][0]['status'],'single-layout gap')

    def test_two_layouts_with_same_pixels_retain_every_donor_origin_and_coordinate(self):
        a=report();b=report('two','MobileB','AndroidB');b['correspondences'][0]['source']['chapter']='Chapter4'
        row=self.combine(a,b)
        self.assertEqual(row['status'],'consistent gap proposal')
        self.assertFalse(row['reviewed'])
        self.assertEqual(len(row['donors'][0]['origins']),2)
        self.assertEqual(row['witnesses'][0]['positions'],[[1,1]])

    def test_different_donor_pixels_and_port_snapshots_are_blocked(self):
        a=report();b=report('two','MobileB','AndroidB',pixel='different')
        self.assertIn('different native donor pixels across maps',self.combine(a,b)['blockers'])
        b=report('two','MobileB','AndroidB');b['correspondences'][0]['crop_sha256']['port']='changed'
        self.assertIn('different port snapshots; re-export after a common refresh',self.combine(a,b)['blockers'])

    def test_transparent_android_reference_does_not_become_a_repair(self):
        a=report();a['correspondences'][0]['crop_visible']['android']=False
        self.assertIn('Android reference transparent or unavailable',self.combine(a,report('two','M2','A2'))['blockers'])

    def test_forced_android_remaps_warnings_and_animation_protect_edits(self):
        for action in ('Forced Android cell','Mobile cell remap'):
            a=report();a['correspondences'][0]['provenance']['history']=[{'action':action}]
            self.assertIn('existing authored cell edit or converter warning',self.combine(a,report('two','M2','A2'))['blockers'])
        a=report();a['correspondences'][0]['animation_unknown']=True
        self.assertIn('animation detected or metadata unknown',self.combine(a)['blockers'])

    def test_same_pixels_but_new_authored_edit_is_not_dropped_as_duplicate(self):
        a=report();b=deepcopy(a);b['correspondences'][0]['provenance']['history']=[{'action':'Forced Android cell'}]
        result=combine_reports([a,b,report('two','M2','A2')])
        self.assertEqual(result['duplicate_exports_ignored'],0)
        self.assertEqual(result['destinations'][0]['status'],'blocked / review')

    def test_healthy_cells_are_not_proposed_as_gap_repairs(self):
        a=report();a['correspondences'][0]['status']='matching source geometry'
        self.assertEqual(self.combine(a)['status'],'no gap repair needed')

    def test_old_exports_are_explicitly_counted_and_reading_is_read_only(self):
        a=report();a.pop('crop_fingerprint')
        self.assertEqual(combine_reports([a])['older_reports_skipped'],1)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'seams.jsonl';path.write_text(json.dumps(report())+'\n'+json.dumps(report('two'))+'\n')
            before=path.read_bytes();result=read_reports([path]);self.assertEqual(len(result),2)
            self.assertEqual(path.read_bytes(),before)

    def test_source_validation_rejects_stale_export_before_using_layout(self):
        m,a=maps.record(),maps.record('android');r=report()
        r.update(mobile=m.key,android=a.key,mobile_sha256='wrong',android_sha256=a.raw_hash)
        with self.assertRaisesRegex(ValueError,'sources'):
            validate_sources([r],MapCatalogue([m],[a]))


class CropMetadataTests(unittest.TestCase):
    setUp=seam_fixtures.AnalysisTests.setUp
    rebuild=seam_fixtures.AnalysisTests.rebuild
    analyze=seam_fixtures.AnalysisTests.analyze

    def test_report_fingerprints_and_visibility_support_combining(self):
        r,_=self.analyze()
        self.assertEqual(r['crop_fingerprint'],'rgba-transparent-rgb-zero-v1')
        self.assertTrue(r['layout_signature'])
        self.assertTrue(all(g['crop_visible']['android'] for g in r['correspondences']))

    def test_android_and_port_transparency_are_distinguished_from_loss(self):
        self.original.paste((0,0,0,0),(5*32,0,6*32,32))
        from tests.test_tileset_matching import png
        self.data.obb_files['mc5_0.png']=png(self.original)
        self.port.paste((0,0,0,0),(5*32,0,6*32,32))
        self.trace.output=self.port
        row=next(g for g in self.analyze()[0]['correspondences'] if g['target_tile']==5)
        self.assertEqual(row['status'],'transparent in Android and port')

    def test_changed_native_graphics_or_port_edit_invalidates_an_unchanged_map(self):
        r,_=self.analyze()
        with patch('ffd.sprites.mobile_tile_to_android.make_source_provider',return_value=self.source_provider):
            validate_snapshots([r],self.data,self.provider)
            self.source.paste((100,0,0,255),(16,0,32,16))
            with self.assertRaisesRegex(ValueError,'Graphics or authored'):
                validate_snapshots([r],self.data,self.provider)


class CombinedWidgetTests(unittest.TestCase):
    setUp=maps.MapWidgetTests.setUp

    def test_combined_review_opens_without_installing_or_saving(self):
        from ffd.maps.seam_checker import SeamChecker
        checker=SeamChecker(self.tab);checker.window=self.root
        source=Path(self.directory.name)/'review.json';source.write_text(json.dumps(report()))
        before=deepcopy(self.tab.choices.document)
        with patch('ffd.gui_stub.filedialog.askopenfilenames',return_value=[str(source)]),patch('ffd.maps.reconstruction_review.validate_sources'),patch('ffd.maps.reconstruction_review.validate_snapshots'):
            win=open_combined_review(checker);self.root.update()
            self.assertTrue(win.winfo_exists());self.assertEqual(self.tab.choices.document,before)
            win.destroy()
