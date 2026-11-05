import unittest
from copy import deepcopy
from unittest.mock import patch
from PIL import Image,ImageDraw
import numpy as np

from ffd.maps.tile_quality import tile_structure
from ffd.maps.seam_analysis import edge_contrast,discover_alignments
from ffd.maps.linking import MapCatalogue,CounterpartIndex
from ffd.maps.reconstruction_review import combine_reports
from tests import test_seam_checker as seams
from tests.test_reconstruction_review import report


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.native=Image.new('RGBA',(16,16),'black')
        draw=ImageDraw.Draw(self.native);draw.rectangle((3,3,12,12),fill='red');draw.rectangle((6,6,9,9),fill='green')

    def test_wrong_interior_with_identical_outer_edges_escapes_seam_score_but_is_flagged(self):
        wrong=Image.new('RGBA',(16,16),'black')
        ImageDraw.Draw(wrong).rectangle((3,3,7,12),fill='green')
        neighbor=Image.new('RGBA',(16,16),'black')
        self.assertEqual(edge_contrast(self.native,neighbor,'right'),edge_contrast(wrong,neighbor,'right'))
        result=tile_structure(self.native,wrong)
        self.assertTrue(result['review']);self.assertGreater(result['color_partition_difference'],.15)

    def test_bijective_palette_changes_preserve_structure_and_integer_scaling(self):
        pixels=np.array(self.native);changed=pixels.copy()
        changed[:,:,:3]=255-changed[:,:,:3]
        image=Image.fromarray(changed).resize((32,32),Image.Resampling.NEAREST)
        result=tile_structure(self.native,image)
        self.assertTrue(result['same_palette_topology']);self.assertFalse(result['same_pixels'])
        self.assertEqual(result['color_partition_difference'],0);self.assertFalse(result['review'])

    def test_alpha_difference_and_transparent_rgb(self):
        blank=Image.new('RGBA',(16,16),(123,45,67,0))
        self.assertTrue(tile_structure(self.native,blank)['review'])
        hidden=Image.new('RGBA',(16,16),(1,2,3,0))
        self.assertTrue(tile_structure(blank,hidden)['same_pixels'])
        self.assertFalse(tile_structure(blank,self.native)['review'])

    def test_flat_and_all_unique_color_tiles_do_not_prove_shape_correspondence(self):
        flat=Image.new('RGBA',(16,16),'blue')
        self.assertFalse(tile_structure(flat,Image.new('RGBA',(16,16),'red'))['informative'])
        pixels=np.zeros((16,16,4),dtype=np.uint8);pixels[:,:,0]=np.arange(256,dtype=np.uint8).reshape(16,16);pixels[:,:,3]=255
        unique=Image.fromarray(pixels)
        r=tile_structure(unique,unique.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
        self.assertFalse(r['informative']);self.assertEqual(r['classification'],'low-information pattern')

    def test_missing_reference_is_not_a_zero_error_measurement(self):
        self.assertEqual(tile_structure(None,self.native)['classification'],'reference unavailable')

    def test_two_color_pixel_art_is_informative_without_flat_tile_false_confidence(self):
        binary=Image.new('RGBA',(16,16),'black');ImageDraw.Draw(binary).rectangle((4,4,11,11),fill='white')
        wrong=Image.new('RGBA',(16,16),'black')
        result=tile_structure(binary,wrong)
        self.assertTrue(result['informative']);self.assertTrue(result['review'])


class EvidenceTests(unittest.TestCase):
    setUp=seams.AnalysisTests.setUp
    rebuild=seams.AnalysisTests.rebuild
    analyze=seams.AnalysisTests.analyze

    def test_layout_pairs_keep_event_agreement_and_disagreement_separate(self):
        cat=MapCatalogue([self.mobile],[self.android])
        index=CounterpartIndex(cat.records,events={self.mobile.key:'left',self.android.key:'right'})
        self.assertEqual(discover_alignments(cat,index)[0][0]['event_evidence'],'differ')
        index.events[self.android.key]='left'
        self.assertEqual(discover_alignments(cat,index)[0][0]['event_evidence'],'agree')
        index.events.clear()
        self.assertEqual(discover_alignments(cat,index)[0][0]['event_evidence'],'unavailable')

    def test_reports_include_interior_comparison_and_do_not_promote_event_agreement(self):
        r,_=self.analyze(event_evidence='agree')
        self.assertEqual(r['event_evidence'],'agree')
        self.assertIn('unconfirmed',r['alignment'])
        self.assertTrue(all('tile_structure' in row for row in r['correspondences']))

    def test_combined_event_support_counts_layout_contexts_not_chapter_dumps(self):
        a=report();a['event_evidence']='agree';b=deepcopy(a);b['mobile']='chapter2';b['mobile_sha256']='chapter2'
        row=combine_reports([a,b])['destinations'][0]
        self.assertEqual(row['donors'][0]['event_agreement_layouts'],1)
        self.assertFalse(row['reviewed'])
