"""Layout-gated correspondence, native baseline seams and read-only UI."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from PIL import Image

from ffd.maps.linking import MapCatalogue, CounterpartIndex
from ffd.maps.seam_analysis import discover_alignments, analyze_pair, repetition, informative, edge_contrast
from ffd.maps.seam_checker import SeamChecker
from ffd.sprites.mobile_tile_to_android import convert_mobile_tileset_to_android
from ffd.tilesets.provenance import TileProvenance
from tests import test_map_linking as maps
from tests.test_tileset_matching import png


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.mobile, self.android = maps.record(), maps.record("android")
        self.words = [1,2,1,2,3,4,3,4,1,2,3,4]
        self.native = {"w":4,"h":3,"layers":[self.words,None],"tilesets":[1,-1],"palettes":[1,0]}
        self.mobile.parsed.update(w=4,h=3,_raw_chunk=b"native")
        self.android.parsed.update(w=4,h=3,layers=[[(0,0,t+4) for t in self.words]])
        self.source = Image.new("RGBA",(256,16))
        for t in range(1,5):
            self.source.paste((30,30,30,255),(t*16,0,t*16+16,16))
        self.custom = self.source.copy()
        self.custom.paste((230,230,230,255),(32,0,48,16))
        self.original = Image.new("RGBA",(512,32))
        self.original.paste((30,30,30,255),(5*32,0,9*32,32))
        self.context = {"map_key":self.android.key,"parsed":self.android.parsed,
                        "resolve_cell":lambda *_:(5,0),"tile_size":32,"overrides":{}}
        self.data = SimpleNamespace(sp_slots={"A":{"capk.dat":b"capk"}},sp_paths={},
                                    obb_files={"mc5_0.png":png(self.original)})
        self.source_provider = lambda *_: self.source
        self.source_provider.describe_source = lambda *_:{"chapter":"Actual","cpk_entry":1,"palette":1,"palette_kind":"native"}
        self.spec = {"mobile_source":{"chapter":"Actual","cpk_entry":1,"palette":4,"palette_kind":"custom"},
            "android_target":{"mc_id":5,"variant":0,"output_size":[512,32],"fill_from_android":False},
            "cell_map":{f"{t+4},0":{"mobile_col":t,"mobile_row":0} for t in range(1,5)}}
        self.rebuild()
        for mock in (patch("ffd.maps.seam_analysis.parse_map",side_effect=lambda raw:deepcopy(self.native)),
                     patch("ffd.maps.seam_analysis.make_source_provider",return_value=self.source_provider),
                     patch("ffd.maps.seam_analysis.parse_capk",return_value={"tiles":[[0]*11 for _ in range(256)]}),
                     patch("ffd.maps.seam_analysis.animated_tiles",return_value=set())):
            mock.start();self.addCleanup(mock.stop)

    def rebuild(self):
        self.trace = TileProvenance()
        self.port = convert_mobile_tileset_to_android(self.custom,self.spec,trace=self.trace)
        self.provider = lambda *_:self.port
        self.provider.provenance = {(5,0):self.trace}

    def analyze(self, **kwargs):
        return analyze_pair(self.mobile,self.android,0,0,self.context,self.provider,self.data,**kwargs)

    def test_consistent_renumbering_and_absent_trailing_layers_find_full_match(self):
        pairs, warnings = discover_alignments(MapCatalogue([self.mobile],[self.android]))
        self.assertEqual(len(pairs),1)
        self.assertEqual(pairs[0]["evidence"],"exact full-map repetition")
        self.assertFalse(pairs[0]["reviewed"])
        self.assertFalse(warnings)

    def test_nonmatching_layout_and_dimensions_do_not_propose_alignment(self):
        self.android.parsed['layers'][0][1]=(0,0,9)
        self.assertFalse(discover_alignments(MapCatalogue([self.mobile],[self.android]))[0])
        with self.assertRaisesRegex(ValueError,"exact repetition"):
            self.analyze()
        self.android.parsed['w']=5
        with self.assertRaisesRegex(ValueError,"dimensions differ"):
            self.analyze()

    def test_all_unique_or_flat_planes_do_not_supply_layout_evidence(self):
        self.assertFalse(informative([1]*100+[2,3,4]))
        self.assertFalse(informative(list(range(100))))
        self.assertNotEqual(repetition([[0,1,1]]),repetition([[2,0,0]]))

    def test_chapter_occurrences_remain_ambiguous_and_numeric_ids_do_not_pair(self):
        other=maps.record(chapter="Other",mid=999)
        other.parsed.update(w=4,h=3,_raw_chunk=b"other")
        pairs,_=discover_alignments(MapCatalogue([self.mobile,other],[self.android]))
        self.assertEqual({p['mobile'] for p in pairs},{self.mobile.key,other.key})

    def test_independent_review_is_hash_bound_and_retains_layer_scope(self):
        self.android.parsed['layers'][0][1]=(0,0,9)
        row=maps.pair(self.mobile,self.android,independent_of_tile_matching=True,layers=[[0,0]])
        index=CounterpartIndex({self.mobile.key:self.mobile,self.android.key:self.android},reviewed=[row])
        pairs,_=discover_alignments(MapCatalogue([self.mobile],[self.android]),index)
        self.assertTrue(pairs[0]['reviewed'])
        row['mobile_sha256']='stale'
        self.assertFalse(discover_alignments(MapCatalogue([self.mobile],[self.android]),index)[0])

    def test_stale_context_hidden_or_incomplete_planes_are_rejected(self):
        self.context['map_key']='different'
        with self.assertRaisesRegex(ValueError,'context changed'):self.analyze()
        self.context['map_key']=self.android.key
        self.context['parsed']={**self.android.parsed,'layers':[[]]}
        with self.assertRaisesRegex(ValueError,'Enable Android layer'):self.analyze()

    def test_origins_include_native_palette_and_actual_custom_palette(self):
        report,assets=self.analyze()
        self.assertEqual(len(report['correspondences']),4)
        row=next(r for r in report['correspondences'] if r['source_tile']==2)
        self.assertEqual(row['source']['palette'],1)
        self.assertEqual(row['target_cell'],[6,0])
        self.assertEqual(row['provenance']['contributors'][0]['source']['palette'],4)
        self.assertEqual(row['status'],'matching source geometry')
        self.assertFalse(row['suggested_remap']['reviewed'])
        self.assertEqual(row['suggested_remap']['record']['src_chapter'],'Actual')
        self.assertEqual(len(row['positions']),3)
        self.assertEqual(assets[row['id']]['mobile'].size,(16,16))
        json.dumps(report)

    def test_excess_edge_contrast_detects_new_palette_joins_without_row_wrap(self):
        report,_=self.analyze()
        self.assertTrue(report['seams'])
        for seam in report['seams']:
            self.assertGreater(seam['excess'],.08)
            self.assertGreater(seam['scores']['port'],max(seam['scores']['mobile'],seam['scores']['android']))
            for x,y in seam['positions']:
                self.assertLess(x,3) if seam['direction']=='right' else self.assertLess(y,2)

    def test_native_sharp_edges_are_not_reported_as_new_seams(self):
        self.source=self.custom.copy()
        self.original=self.port.copy()
        self.data.obb_files['mc5_0.png']=png(self.original)
        self.assertFalse(self.analyze()[0]['seams'])

    def test_hidden_rgb_is_ignored_but_alpha_gaps_are_measured(self):
        black=Image.new('RGBA',(16,16),(0,0,0,0));white=Image.new('RGBA',(32,32),(255,255,255,0))
        self.assertEqual(edge_contrast(black,white,'right'),0)
        self.assertGreater(edge_contrast(black,Image.new('RGBA',(32,32),'white'),'right'),.9)

    def test_threshold_is_adjustable_and_invalid_values_rejected(self):
        self.assertFalse(self.analyze(threshold=1)[0]['seams'])
        with self.assertRaises(ValueError):self.analyze(threshold=-1)

    def test_animation_excluded_by_default_but_donor_origins_retained(self):
        with patch('ffd.maps.seam_analysis.animated_tiles',return_value={5,6,7,8}):
            report,_=self.analyze()
            self.assertFalse(report['seams'])
            self.assertEqual(len(report['correspondences']),4)
            self.assertTrue(report['skipped_boundaries']['animated'])
            self.assertTrue(self.analyze(include_animated=True)[0]['seams'])

    def test_unknown_animation_is_not_presented_as_verified_static(self):
        with patch('ffd.maps.seam_analysis.animated_tiles',return_value=None):
            report,_=self.analyze()
            self.assertTrue(all(r['animation_unknown'] for r in report['correspondences']))

    def test_source_mismatch_and_flips_are_disclosed(self):
        self.spec['cell_map']['6,0'].update(mobile_col=3,flip_h=True)
        self.rebuild()
        row=next(r for r in self.analyze()[0]['correspondences'] if r['target_tile']==6)
        self.assertEqual(row['status'],'different or untraced donor')
        self.assertTrue(row['provenance']['contributors'][0]['flip_h'])

    def test_conflicting_coordinate_witnesses_do_not_supply_a_recipe(self):
        # A view override can collapse two distinct Android slots into one MC.
        self.android.parsed['layers'][0]=[(0,0,5) if t in (1,3) else (0,1,5) for t in self.words]
        report,_=self.analyze(reviewed=True)
        self.assertTrue(all(r['conflict'] for r in report['correspondences']))
        self.assertTrue(all(r['suggested_remap'] is None for r in report['correspondences']))

    def test_missing_reference_is_skipped_not_silently_scored_zero(self):
        self.data.obb_files={}
        report,_=self.analyze()
        self.assertFalse(report['seams'])
        self.assertTrue(report['skipped_boundaries']['unavailable tile'])

    def test_view_overrides_do_not_replace_the_native_android_baseline(self):
        self.context['resolve_cell']=lambda *_:(9,0)
        self.context['overrides']={(9,0):(5,0)}
        self.data.obb_files['mc9_0.png']=png(self.original)
        self.data.obb_files['mc5_0.png']=png(Image.new('RGBA',(512,32),'red'))
        report,assets=self.analyze()
        row=report['correspondences'][0]
        self.assertEqual(row['target'],[5,0])
        self.assertEqual(row['android_reference_target'],[9,0])
        self.assertEqual(assets[0]['android'].getpixel((0,0)),(30,30,30,255))

    def test_transparent_mobile_witness_is_not_a_reconstruction_suggestion(self):
        self.source.paste((0,0,0,0),(16,0,32,16))
        report,_=self.analyze()
        row=next(r for r in report['correspondences'] if r['source_tile']==1)
        self.assertEqual(row['status'],'native source transparent')
        self.assertIsNone(row['suggested_remap'])

    def test_read_only_analysis_does_not_change_input_images_or_spec(self):
        images=[im.tobytes() for im in (self.source,self.original,self.port)]
        spec=deepcopy(self.spec);context=deepcopy(self.context['parsed'])
        self.analyze()
        self.assertEqual(images,[im.tobytes() for im in (self.source,self.original,self.port)])
        self.assertEqual(spec,self.spec);self.assertEqual(context,self.context['parsed'])


class WidgetTests(unittest.TestCase):
    setUp=maps.MapWidgetTests.setUp
    choose=maps.MapWidgetTests.choose

    def test_dialog_scans_without_pairing_or_saving_and_rejects_stale_results(self):
        checker=SeamChecker(self.tab)
        pair={'mobile':self.mobile.key,'android':self.android.key,'mobile_layer':0,'android_layer':0,
              'evidence':'exact full-map repetition','reviewed':False}
        self.choose('android',self.android.key)
        before=deepcopy(self.tab.choices.document)
        with patch('ffd.maps.seam_checker.discover_alignments',return_value=([pair],[])):
            win=checker.open();deadline=time.monotonic()+3
            while checker.poll_job and time.monotonic()<deadline:self.root.update();time.sleep(.01)
        self.assertEqual(len(checker.visible),1)
        self.assertFalse(checker.pair_tree.selection())
        self.assertEqual(self.tab.choices.document,before)
        win.geometry('980x780');self.root.update()
        self.assertTrue(checker.canvases['port'].winfo_ismapped())
        self.assertTrue(checker.details.winfo_ismapped())
        self.assertTrue(checker.bottom.winfo_ismapped())
        self.assertGreater(checker.notebook.winfo_height(),100)
        self.assertLess(checker.details.winfo_rooty()+checker.details.winfo_height(),win.winfo_rooty()+win.winfo_height())
        checker.invalidate()
        self.assertFalse(checker.visible)
        self.assertFalse(checker.pair_tree.get_children())
        checker.close()

    def test_seam_marker_scales_and_never_changes_exported_pixels(self):
        view=self.choose('android_mobile_ts',self.android.key)
        image=view.viewer._img.tobytes()
        view._seam_marker=(self.android.key,1,1,'right');view._draw_cell_marker()
        canvas=view.viewer.canvas
        first=canvas.coords(canvas.find_withtag('seam-review-edge')[0])
        view.viewer.zoom_in()
        second=canvas.coords(canvas.find_withtag('seam-review-edge')[0])
        self.assertEqual(second,[n*2 for n in first])
        self.assertEqual(image,view.viewer._img.tobytes())

    def test_origin_preview_export_and_stale_routing_guard(self):
        view=self.choose('android_mobile_ts',self.android.key)
        view._render_context={'map_key':self.android.key,'parsed':self.android.parsed,
            'resolve_cell':lambda *_:(5,0),'overrides':{},'tile_size':32}
        checker=SeamChecker(self.tab)
        with patch('ffd.maps.seam_checker.discover_alignments',return_value=([],[])):
            checker.open();deadline=time.monotonic()+3
            while checker.poll_job and time.monotonic()<deadline:self.root.update();time.sleep(.01)
        group={'id':0,'source':{'chapter':'NativeChapter','cpk_entry':9,'palette':2},'source_cell':[2,0],
            'target':[5,0],'target_tile':1,'target_cell':[1,0],'positions':[[0,0]],'status':'different or untraced donor',
            'conflict':False,'animated':False,'animation_unknown':True,'provenance':None,
            'android_reference_target':[5,0],'android_reference_variant':0}
        report={'schema':'fforacle-seam-review-v1','mobile':self.mobile.key,'android':self.android.key,
            'mobile_sha256':self.mobile.raw_hash,'android_sha256':self.android.raw_hash,'mobile_layer':0,'android_layer':0,
            'dimensions':[2,2],'alignment':'exact repetition candidate; identity unconfirmed',
            'correspondences':[group],'seams':[]}
        tile=Image.new('RGBA',(16,16),'blue')
        provider=lambda *_:None
        checker.provider_snapshot=provider
        with patch.object(self.tab,'mobile_tile_provider',return_value=provider):
            checker._display((report,{0:{'mobile':tile,'android':tile,'port':tile}}))
            checker.notebook.select(1);checker.mapping_tree.selection_set('0');self.root.update()
            checker.select('mapping')
            self.assertIn('NativeChapter',checker.details.get('1.0','end'))
            self.assertIsNotNone(checker.canvases['mobile']._seam_photo)
            group['tile_structure']={'classification':'reference unavailable','review':False}
            checker.select('mapping')
            self.assertIn('reference unavailable',checker.details.get('1.0','end'))
            self.assertNotIn('Alpha difference:',checker.details.get('1.0','end'))
            checker.interior_only.set(True);checker._populate_mappings()
            self.assertFalse(checker.mapping_tree.get_children());self.assertIsNone(checker.selection)
            checker.interior_only.set(False);checker._populate_mappings()
            checker.mapping_tree.selection_set('0');checker.select('mapping')
            self.assertTrue(checker.locate())
            path=Path(self.directory.name)/'review.json'
            with patch('ffd.maps.seam_checker.filedialog.asksaveasfilename',return_value=str(path)):
                checker.export()
            self.assertEqual(json.loads(path.read_text())['correspondences'][0]['source']['palette'],2)
            view._render_context['overrides']={(5,0):(9,0)}
            with patch('ffd.maps.seam_checker.filedialog.asksaveasfilename') as dialog:
                checker.export()
                dialog.assert_not_called()
            self.assertIsNone(checker.report)
        checker.close()


if __name__=='__main__':unittest.main()
