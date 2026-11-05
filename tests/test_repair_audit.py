import unittest
from types import SimpleNamespace
from PIL import Image
from ffd.maps.repair_audit import audit_change,context_signature


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.record=SimpleNamespace(key='android/a',raw_hash='hash')
        self.context={'map_key':self.record.key,'parsed':{'w':2,'h':1,'layers':[[(0,0,1),(0,0,2)]]},'resolve_cell':lambda *_:(5,0)}
        self.before=Image.new('RGBA',(96,32),(20,20,20,255));self.after=self.before.copy()
        self.after.paste((240,240,240,255),(32,0,64,32));self.original=self.before.copy()

    def audit(self):
        return audit_change([(self.record,self.context)],lambda *_:self.before,lambda *_:self.after,
                            lambda *_:self.original,(5,0),[1])

    def test_new_extra_boundary_is_reported_even_without_mobile_counterpart(self):
        report=self.audit();self.assertEqual(len(report['boundary_patterns']),1)
        self.assertTrue(report['boundary_patterns'][0]['introduced_flag'])
        self.assertEqual(report['affected_records'][0]['tile_uses'],1)

    def test_clear_neighbors_are_included_and_missing_references_are_not_zero(self):
        self.context['parsed']['layers'][0][1]=(0,0,0)
        self.assertEqual(self.audit()['affected_records'][0]['boundaries'],1)
        result=audit_change([(self.record,self.context)],lambda *_:self.before,lambda *_:self.after,
                            lambda *_:None,(5,0),[1])
        self.assertFalse(result['boundary_patterns'][0]['reference_available'])
        self.assertFalse(result['boundary_patterns'][0]['introduced_flag'])

    def test_identical_bank_graphics_share_pattern_but_keep_both_records(self):
        other=SimpleNamespace(key='android/b',raw_hash='other')
        context={**self.context,'map_key':other.key}
        r=audit_change([(self.record,self.context),(other,context)],lambda *_:self.before,lambda *_:self.after,
                       lambda *_:self.original,(5,0),[1])
        self.assertEqual(len(r['boundary_patterns']),1);self.assertEqual(len(r['boundary_patterns'][0]['occurrences']),2)
        self.assertEqual(len(r['affected_records']),2)

    def test_stale_context_rejected(self):
        self.context['map_key']='old'
        with self.assertRaises(ValueError):self.audit()

    def test_unrepaired_neighbor_is_reported_without_treating_clear_words_as_art(self):
        self.before.paste((0,0,0,0),(64,0,96,32));self.after.paste((0,0,0,0),(64,0,96,32))
        report=self.audit()
        self.assertEqual(report['unfilled_adjacent_art'][0]['tile'],2)
        self.assertEqual(report['unfilled_adjacent_art'][0]['occurrences'][0]['cell'],[1,0])
        self.context['parsed']['layers'][0][1]=(0,0,0)
        self.assertFalse(self.audit()['unfilled_adjacent_art'])
